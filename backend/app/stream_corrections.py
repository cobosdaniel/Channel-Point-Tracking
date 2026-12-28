import json
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from db import _STREAK_KEY, get_connection


ReportKind = Literal["missed_stream", "streak_error"]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
StreakCount = Annotated[int, Field(strict=True, ge=0, le=2147483647)]


class CorrectionReport(BaseModel):
    kind: ReportKind
    stream_started_at: AwareDatetime
    details: Notes

    @model_validator(mode="after")
    def validate_past_stream(self):
        if self.stream_started_at > datetime.now(timezone.utc):
            raise ValueError("Stream start must be in the past.")
        return self


class VerifiedStream(BaseModel):
    model_config = ConfigDict(extra="forbid")

    started_at: AwareDatetime
    ended_at: AwareDatetime

    @model_validator(mode="after")
    def validate_interval(self):
        if _utc_db(self.started_at) >= _utc_db(self.ended_at) or self.ended_at > datetime.now(timezone.utc):
            raise ValueError("Provide a completed stream with an end time after its start time.")
        return self


class VerifiedStreak(BaseModel):
    model_config = ConfigDict(extra="forbid")

    viewer_id: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,64}$")]
    expected_current: StreakCount
    expected_last_session_id: Annotated[int, Field(strict=True, gt=0)] | None
    corrected_current: StreakCount


class VerifiedCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stream: VerifiedStream | None = None
    streaks: list[VerifiedStreak] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_changes(self):
        if self.stream is None and not self.streaks:
            raise ValueError("Supply a verified stream or at least one verified streak correction.")
        if len({streak.viewer_id for streak in self.streaks}) != len(self.streaks):
            raise ValueError("Each viewer can appear only once per correction.")
        return self


class CorrectionConflict(Exception):
    """The requested correction no longer matches the stored data."""


def _utc_db(value):
    return value.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)


def _with_utc_dates(row):
    for field in ("stream_started_at", "created_at", "reviewed_at"):
        if row.get(field) is not None:
            row[field] = row[field].replace(tzinfo=timezone.utc)
    return row


def submit_report(streamer_id, report):
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT twitch_user_id FROM streamers WHERE twitch_user_id = %s FOR UPDATE", (streamer_id,))
        if cursor.fetchone() is None:
            raise CorrectionConflict("The streamer account no longer exists.")
        payload = (streamer_id, report.kind, _utc_db(report.stream_started_at), report.details)
        cursor.execute("""
            SELECT id FROM stream_correction_requests
            WHERE twitch_user_id = %s AND kind = %s AND stream_started_at = %s
              AND BINARY details = %s AND status = 'pending'
            LIMIT 1
        """, payload)
        existing = cursor.fetchone()
        if existing:
            return existing[0]
        cursor.execute("""
            INSERT INTO stream_correction_requests
                (twitch_user_id, kind, stream_started_at, details, created_at)
            VALUES (%s, %s, %s, %s, UTC_TIMESTAMP())
        """, payload)
        request_id = cursor.lastrowid
        conn.commit()
        return request_id


def list_reports(streamer_id):
    with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute("""
            SELECT id, kind, stream_started_at, details, status, created_at, reviewed_at, review_note
            FROM stream_correction_requests
            WHERE twitch_user_id = %s
            ORDER BY id DESC LIMIT 50
        """, (streamer_id,))
        return [_with_utc_dates(row) for row in cursor.fetchall()]


def pending_reports():
    with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute("""
            SELECT c.id, c.twitch_user_id, s.login, c.kind, c.stream_started_at, c.details, c.created_at
            FROM stream_correction_requests c
            JOIN streamers s ON s.twitch_user_id = c.twitch_user_id
            WHERE c.status = 'pending'
            ORDER BY c.id
        """)
        return [_with_utc_dates(row) for row in cursor.fetchall()]


def get_report(request_id):
    with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT * FROM stream_correction_requests WHERE id = %s", (request_id,))
        row = cursor.fetchone()
        if row is None:
            raise CorrectionConflict("Correction request does not exist.")
        if row["changes"] is not None:
            row["changes"] = json.loads(row["changes"])
        return _with_utc_dates(row)


def find_streaks(streamer_id, usernames):
    placeholders = ",".join(["%s"] * len(usernames))
    with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
        cursor.execute(f"""
            SELECT viewer_twitch_id AS viewer_id, user_name, current_streak,
                   longest_streak, previous_streak, last_session_id
            FROM viewer_streaks
            WHERE twitch_user_id = %s AND reward_title = %s
              AND LOWER(user_name) IN ({placeholders})
            ORDER BY user_name
        """, (streamer_id, _STREAK_KEY, *(name.lower() for name in usernames)))
        return cursor.fetchall()


def review_report(request_id, reviewer, note, correction=None):
    """Commit a single review and all verified corrections together."""
    with get_connection() as conn, conn.cursor(dictionary=True) as cursor:
        conn.start_transaction()
        try:
            cursor.execute("""
                SELECT twitch_user_id, status FROM stream_correction_requests
                WHERE id = %s FOR UPDATE
            """, (request_id,))
            report = cursor.fetchone()
            if report is None or report["status"] != "pending":
                raise CorrectionConflict("Correction request must exist and be pending.")
            changes = _apply_correction(cursor, report["twitch_user_id"], correction) if correction else None
            status = "approved" if correction else "rejected"
            cursor.execute("""
                UPDATE stream_correction_requests
                SET status = %s, reviewed_at = UTC_TIMESTAMP(), reviewed_by = %s,
                    review_note = %s, changes = %s
                WHERE id = %s
            """, (status, reviewer, note, json.dumps(changes) if changes else None, request_id))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return changes


def _apply_correction(cursor, streamer_id, correction):
    changes = {}
    if correction.stream:
        changes["stream"] = _record_missing_stream(cursor, streamer_id, correction.stream)
    if correction.streaks:
        changes["streaks"] = [
            _correct_viewer_streak(cursor, streamer_id, streak)
            for streak in sorted(correction.streaks, key=lambda item: item.viewer_id)
        ]
    return changes


def _record_missing_stream(cursor, streamer_id, stream):
    started_at, ended_at = _utc_db(stream.started_at), _utc_db(stream.ended_at)
    cursor.execute("""
        SELECT id FROM stream_sessions
        WHERE twitch_user_id = %s AND accounting_uncertain=0 AND started_at < %s AND (ended_at IS NULL OR ended_at > %s)
        LIMIT 1 FOR UPDATE
    """, (streamer_id, ended_at, started_at))
    if cursor.fetchone():
        raise CorrectionConflict("A recorded session already overlaps the verified stream.")

    # This historical row has no complete attendance record. It is visible in
    # analytics and its verified streak changes are applied separately.
    cursor.execute("""
        INSERT INTO stream_sessions
            (twitch_user_id, started_at, ended_at, counts_toward_streak, required_day)
        VALUES (%s, %s, %s, 0, 0)
    """, (streamer_id, started_at, ended_at))
    return {
        "session_id": cursor.lastrowid,
        "started_at": started_at.replace(tzinfo=timezone.utc).isoformat(),
        "ended_at": ended_at.replace(tzinfo=timezone.utc).isoformat(),
    }


def _correct_viewer_streak(cursor, streamer_id, streak):
    key = (streamer_id, streak.viewer_id, _STREAK_KEY)
    cursor.execute("""
        SELECT current_streak, longest_streak, previous_streak, last_session_id
        FROM viewer_streaks
        WHERE twitch_user_id = %s AND viewer_twitch_id = %s AND reward_title = %s
        FOR UPDATE
    """, key)
    before = cursor.fetchone()
    if before is None:
        raise CorrectionConflict(f"Viewer {streak.viewer_id} has no streak history on this channel.")
    cursor.execute("""
        SELECT event_id FROM streak_recovery_attempts
        WHERE twitch_user_id = %s AND viewer_id = %s AND restore_count > 0 AND result IS NULL
        LIMIT 1 FOR UPDATE
    """, (streamer_id, streak.viewer_id))
    if cursor.fetchone():
        raise CorrectionConflict(f"Viewer {streak.viewer_id} has a Twitch streak restoration pending.")
    if (before["current_streak"], before["last_session_id"]) != (
        streak.expected_current, streak.expected_last_session_id
    ):
        raise CorrectionConflict(f"Viewer {streak.viewer_id}'s streak has changed since verification.")
    if before["current_streak"] == streak.corrected_current:
        raise CorrectionConflict(f"Viewer {streak.viewer_id}'s streak already has the corrected value.")

    after = {
        **before,
        "current_streak": streak.corrected_current,
        "longest_streak": max(before["longest_streak"], streak.corrected_current),
    }
    cursor.execute("""
        UPDATE viewer_streaks SET current_streak = %s, longest_streak = %s,
            recovery_used=1, free_recovery_closed=1
        WHERE twitch_user_id = %s AND viewer_twitch_id = %s AND reward_title = %s
    """, (after["current_streak"], after["longest_streak"], *key))
    return {"viewer_id": streak.viewer_id, "before": before, "after": after}
