"""Review stream corrections using operator database access."""

import argparse
import json
from pathlib import Path

from pydantic import TypeAdapter, ValidationError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List pending requests.")
    show = commands.add_parser("show", help="Show a request and optionally look up channel viewer streaks.")
    show.add_argument("request_id", type=int)
    show.add_argument("--viewer", action="append", default=[], metavar="USERNAME")
    for name in ("approve", "reject"):
        review = commands.add_parser(name)
        review.add_argument("request_id", type=int)
        review.add_argument("--reviewer", required=True, help="Operator identity for the audit record.")
        review.add_argument("--note", required=True, help="Review outcome visible to the streamer.")
        if name == "approve":
            review.add_argument("--changes", required=True, type=Path, metavar="FILE")
    args = parser.parse_args()

    from stream_corrections import (
        CorrectionConflict, Notes, VerifiedCorrection, find_streaks, get_report,
        pending_reports, review_report,
    )

    try:
        if args.command == "list":
            result = pending_reports()
        elif args.command == "show":
            result = get_report(args.request_id)
            if args.viewer:
                result["viewers"] = find_streaks(result["twitch_user_id"], args.viewer)
        else:
            reviewer = args.reviewer.strip()
            if not 1 <= len(reviewer) <= 128:
                parser.error("Reviewer identity must contain 1–128 characters.")
            note = TypeAdapter(Notes).validate_python(args.note)
            correction = None
            if args.command == "approve":
                correction = VerifiedCorrection.model_validate_json(args.changes.read_bytes())
            changes = review_report(args.request_id, reviewer, note, correction)
            result = {"id": args.request_id, "status": "approved" if correction else "rejected", "changes": changes}
    except (CorrectionConflict, OSError, ValidationError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
