import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Paper } from "@mui/material";
import { apiFetch } from "../lib/apiFetch";
import { ALL_TIME } from "../lib/dateFilter";
import type { DateFilterState } from "../lib/dateFilter";
import QuickDateFilter from "./QuickDateFilter";
import RedemptionHistory from "./RedemptionHistory";
import type { Session } from "../lib/redemptionHistory";

type Recap = Session & { total_events: number; unique_viewers: number; unique_checkins: number | null };
type TrackerEntry = { user_name: string; count: number };
type PointsEntry = {
  user_name: string; total_points: number; count_1st: number; count_2nd: number;
  count_3rd: number; count_lurker: number; count_checkin: number;
};
type FeedEvent = { user_name: string; reward_title: string; redeemed_at: string };
type Streak = { user_name: string; streak: number; longest_streak: number };

// Hold the last successful value during live refreshes. A different filter
// must never show the previous filter's totals.
function useOverviewData<T>(path: string | null, revision: number) {
  const [attempt, retry] = useState(0);
  const [result, setResult] = useState<{ path: string; value?: T; failed?: boolean }>();
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const { signal } = controller;
    apiFetch(path, { signal }).then(async response => {
      if (!response.ok) throw new Error();
      const value: T = await response.json();
      if (!signal.aborted) setResult({ path, value });
    }).catch(() => {
      if (!signal.aborted) setResult({ path, failed: true });
    });
    return () => controller.abort();
  }, [path, revision, attempt]);
  const current = result?.path === path ? result : undefined;
  return {
    data: current?.value,
    notice: current?.failed
      ? <div role="alert">Couldn’t load data. <Button onClick={() => retry(n => n + 1)}>Retry</Button></div>
      : path && !current ? <div role="status" className="studio-note">Loading…</div> : null,
  };
}

function boardPath(path: string, range: DateFilterState, reward?: string) {
  const params = new URLSearchParams();
  if (reward) params.set("reward_id", reward);
  if (range.from) params.set("from_date", range.from);
  if (range.to) params.set("to_date", range.to);
  return path + "?" + params;
}

function Expand({ size, expanded, onToggle }: { size: number; expanded: boolean; onToggle: () => void }) {
  return size > 5 && <button type="button" className="expand-board" aria-expanded={expanded} onClick={onToggle}>
    {expanded ? "Show less ↑" : "Show all " + size + " ↓"}
  </button>;
}

function RecapStrip({ revision, zone, liveSession }: { revision: number; zone: string; liveSession?: number }) {
  const { data, notice } = useOverviewData<Recap | null>("/api/analytics/recap", revision);
  if (!data) return notice || <div className="studio-note">Your first recorded stream will appear here.</div>;
  const started = new Date(data.started_at);
  const date = started.toLocaleString(undefined, {
    timeZone: zone, month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });
  return (
    <section className="recap-strip" aria-label="Stream summary">
      <div className="recap-date">
        <h2>{liveSession === data.session_id && !data.ended_at ? "This stream" : "Last stream"}</h2>
        <time dateTime={data.started_at}>{date} · {zone}</time>
      </div>
      <div className="recap-counts">
        <div><strong>{data.total_events.toLocaleString()}</strong><span>Redemptions</span></div>
        <div><strong>{data.unique_viewers.toLocaleString()}</strong><span>Unique redeemers</span></div>
        {data.unique_checkins === null
          ? <div><Link to="/dashboard/settings">Set check-in reward</Link></div>
          : <div><strong>{data.unique_checkins.toLocaleString()}</strong><span>Check-ins</span></div>}
      </div>
      <Link className="recap-link" to="/dashboard/analytics">View analytics</Link>
    </section>
  );
}

function PointsBreakdown({ entry }: { entry: PointsEntry }) {
  const parts = [
    [entry.count_1st, "1st"], [entry.count_2nd, "2nd"], [entry.count_3rd, "3rd"],
    [entry.count_lurker, "Lurker"], [entry.count_checkin, "Check-in"],
  ].filter(([count]) => count).map(([count, name]) => name + " × " + count);
  return <small>{parts.join(" · ")}</small>;
}

type OverviewProps = {
  liveSession?: number;
  revision: number;
  redemptions: FeedEvent[];
  zone: string;
  rewardId: string;
  rewardSelect: React.ReactNode;
  streaks: Streak[];
  streakLoading: boolean;
  streakActions: React.ReactNode;
  configured: boolean;
};

export default function Overview({ revision, redemptions, zone, rewardId, rewardSelect, liveSession,
  streaks, streakLoading, streakActions, configured }: OverviewProps) {
  const [trackerFilter, setTrackerFilter] = useState(ALL_TIME);
  const [pointsFilter, setPointsFilter] = useState(ALL_TIME);
  const [allTracker, setAllTracker] = useState(false);
  const [allPoints, setAllPoints] = useState(false);
  const [allStreaks, setAllStreaks] = useState(false);
  const tracker = useOverviewData<TrackerEntry[]>(
    rewardId ? boardPath("/api/leaderboard", trackerFilter, rewardId) : null, revision);
  const points = useOverviewData<PointsEntry[]>(boardPath("/api/points-leaderboard", pointsFilter), revision);
  const time = new Intl.DateTimeFormat(undefined, { timeZone: zone, hour: "numeric", minute: "2-digit" });
  return (
    <div className="overview">
      <RecapStrip key={liveSession ?? "offline"} revision={revision} zone={zone} liveSession={liveSession} />
      <div className="overview-grid">
        <Paper component="section" elevation={0} className="studio-card">
          <div className="studio-section-heading">
            <h2>Recent Redemptions</h2>
            <RedemptionHistory liveSession={liveSession} />
          </div>
          <div className="feed-info"><span>Latest {redemptions.length} {redemptions.length === 1 ? "redemption" : "redemptions"}</span><span>{zone}</span></div>
          <div aria-live="polite" aria-atomic="false">
            {redemptions.length === 0 ? <p className="studio-note">No redemptions yet.</p> :
              <ul className="studio-feed" aria-label="Latest 50 redemptions">
                {redemptions.map((event, i) => (
                  <li key={event.redeemed_at + i}>
                    <b>{event.user_name}</b><span>{event.reward_title}</span>
                    <time dateTime={event.redeemed_at} title={new Date(event.redeemed_at).toLocaleString(undefined, { timeZone: zone })}>
                      {time.format(new Date(event.redeemed_at))}
                    </time>
                  </li>
                ))}
              </ul>}
          </div>
        </Paper>
        <Paper component="section" elevation={0} className="studio-card">
          <div className="studio-section-heading"><h2>Redemption Tracker</h2>{rewardSelect}</div>
          <QuickDateFilter value={trackerFilter} onChange={setTrackerFilter} />
          {tracker.notice || (!tracker.data?.length ? <p className="studio-note">{rewardId ? "No data yet." : "Choose a reward to track."}</p> :
            <>
              <ol className="studio-rankings">
                {tracker.data.slice(0, allTracker ? 20 : 5).map((item, index) => (
                  <li key={item.user_name}><span>#{index + 1}</span><b>{item.user_name}</b><strong>{item.count}</strong></li>
                ))}
              </ol>
              <Expand expanded={allTracker} size={tracker.data.length} onToggle={() => setAllTracker(!allTracker)} />
            </>)}
        </Paper>
        <Paper component="section" elevation={0} className="studio-card">
          <div className="studio-section-heading"><h2>Leaderboard</h2><Link to="/dashboard/settings">Point settings</Link></div>
          <QuickDateFilter value={pointsFilter} onChange={setPointsFilter} />
          {points.notice || (!points.data?.length ? <p className="studio-note">{configured ? "No points earned yet." : "Configure rewards to start tracking points."}</p> :
            <>
              <ol className="studio-rankings">
                {points.data.slice(0, allPoints ? 20 : 5).map((entry, index) => (
                  <li key={entry.user_name}>
                    <span>#{index + 1}</span>
                    <div><b>{entry.user_name}</b><PointsBreakdown entry={entry} /></div>
                    <strong>{entry.total_points} pts</strong>
                  </li>
                ))}
              </ol>
              <Expand expanded={allPoints} size={points.data.length} onToggle={() => setAllPoints(!allPoints)} />
            </>)}
        </Paper>
        <Paper component="section" elevation={0} className="studio-card">
          <div className="studio-section-heading"><h2>Watch Streaks</h2><Link to="/dashboard/settings">Streak settings</Link></div>
          {streaks.length === 0 ? <p className="studio-note">{streakLoading ? "Loading…" : "No check-ins yet."}</p> :
            <ol className="studio-rankings">
              {streaks.slice(0, allStreaks ? 20 : 5).map((entry, index) => (
                <li key={entry.user_name}>
                  <span>#{index + 1}</span><b>{entry.user_name}</b>
                  <div className="streak-values"><strong>current: {entry.streak}</strong><small>best: {entry.longest_streak}</small></div>
                </li>
              ))}
            </ol>}
          <Expand expanded={allStreaks} size={Math.min(streaks.length, 20)} onToggle={() => setAllStreaks(!allStreaks)} />
          {streakActions}
        </Paper>
      </div>
    </div>
  );
}
