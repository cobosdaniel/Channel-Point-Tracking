import type { Filters, Reward, Session } from "./redemptionHistory";
import type { ActivityBin, Community } from "./communityInsights";

export type Range = {
  period: "today" | "7d" | "30d" | "90d" | "all" | "custom" | "session";
  from: string;
  to: string;
  session: Session | null;
};
type Counts = { total_events: number; unique_viewers: number };
export type Metrics = Counts & {
  events_without_viewer_id: number;
  unlinked_events: number;
  stream_count: number;
  linked_events: number;
};
export type Stream = Session & Counts;
export type RewardRow = Reward & Counts & { repeat_viewers: number };
export type Recap = {
  stream: Stream;
  sample_size: number;
  median_events: number | null;
  median_unique_viewers: number | null;
};
export type Report = {
  timezone: string;
  timezone_source: "channel" | "browser" | "utc";
  snapshot: string;
  from_date: string | null;
  to_date: string | null;
  sessions: Session[];
  summary: Metrics;
  previous: Metrics | null;
  streams: Stream[];
  rewards: RewardRow[];
  community: Community;
  recap: Recap | null;
};

export const INITIAL_RANGE: Range = { period: "30d", from: "", to: "", session: null };

export function analyticsQuery(range: Range, browserZone: string) {
  const { period, from, to, session } = range;
  const params = new URLSearchParams({ period, browser_timezone: browserZone });
  if (period === "session") {
    if (!session) return { message: "Choose a stream to see its results." };
    params.set("session_id", String(session.session_id));
  }
  if (period === "custom") {
    if (!from || !to) return { message: "Choose a start and end date." };
    if (from > to) return { message: "The end date must be on or after the start date." };
    params.set("from_date", from);
    params.set("to_date", to);
  }
  return { params };
}

// Pass resolved dates so a relative range stays anchored to the original report.
export function drilldown(report: Report, session: Session | null, reward: Reward | null = null): Filters {
  const filters: Filters = { viewer: "", reward, period: "all", past: null, from: "", to: "" };
  if (session) return { ...filters, period: session.live ? "live" : "past", past: session };
  if (report.from_date && report.to_date) {
    return { ...filters, period: "custom", from: report.from_date, to: report.to_date };
  }
  return filters;
}

const numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
export const numberLabel = (value: number) => numberFormat.format(value);

// A zero baseline has no meaningful percentage increase.
export function comparison(value: number, previous: number) {
  if (previous === value) return "No change";
  if (previous === 0) return "+" + numberLabel(value);
  const percent = Math.abs(value - previous) * 100 / previous;
  return (value > previous ? "+" : "−") + (percent < 0.1 ? "<0.1" : numberLabel(percent)) + "%";
}

export function calendarLabel(date: string) {
  return new Date(date + "T00:00:00Z").toLocaleDateString(undefined, {
    timeZone: "UTC", month: "short", day: "numeric", year: "numeric",
  });
}

// These are calendar dates. UTC arithmetic here intentionally ignores DST and browser timezone.
export function previousDates(first: string, last: string) {
  const start = Date.parse(first);
  const end = Date.parse(last);
  const day = 86_400_000;
  return [new Date(start - (end - start) - day), new Date(start - day)].map(d => d.toISOString().slice(0, 10));
}

// Build only the hours with recorded activity. A legacy recording can span months.
export function activityHours(bins: ActivityBin[]) {
  const hours = new Map<number, Map<number, ActivityBin>>();
  for (const bin of bins) {
    const start = bin.minute - bin.minute % 60;
    const row = hours.get(start) ?? new Map<number, ActivityBin>();
    row.set(bin.minute, bin);
    hours.set(start, row);
  }
  return Array.from(hours.entries()).sort(([a], [b]) => a - b);
}

function csvCell(value: string | number | null | undefined) {
  const text = String(value ?? "");
  // Reward titles can be user-supplied formulas. Protect spreadsheet imports as well as quoting CSV.
  const safe = /^[\t\r\n]|^\s*[=+@-]/.test(text) ? "'" + text : text;
  return '"' + safe.replace(/"/g, '""') + '"';
}

// The API returns every aggregate. Never export only the current chart page or expanded rewards.
export function analyticsCsv(report: Report, selected: Session | null) {
  const { summary, streams, rewards, community } = report;
  const { checkins } = community;
  const columns = [
    "Type", "ID", "Reward", "Previous titles", "Start UTC", "End UTC", "Redemptions", "Unique redeemers",
    "Streams", "Linked events", "Unlinked events", "Events without viewer ID", "From date", "To date",
    "Time zone", "Selected session", "Snapshot UTC", "First-time redeemers", "Returning redeemers",
    "Check-in reward ID", "Check-in participants", "Repeat check-ins", "Beyond check-in",
    "Excluded from activity", "Repeat redeemers", "Second reward ID", "Second reward", "Elapsed minute",
  ] as const;
  const lines = [columns.map(csvCell).join(",")];
  type Row = Partial<Record<typeof columns[number], string | number | null>>;
  const period: Row = {
    "From date": report.from_date, "To date": report.to_date, "Time zone": report.timezone,
    "Selected session": selected?.session_id, "Snapshot UTC": report.snapshot,
  };
  function append(row: Row) {
    lines.push(columns.map(key => csvCell(row[key] ?? period[key])).join(","));
  }
  const comparable = selected || report.from_date;
  append({
    Type: "Summary", Redemptions: summary.total_events, "Unique redeemers": summary.unique_viewers,
    Streams: summary.stream_count, "Linked events": summary.linked_events, "Unlinked events": summary.unlinked_events,
    "Events without viewer ID": summary.events_without_viewer_id,
    "First-time redeemers": comparable ? community.first_time : null,
    "Returning redeemers": comparable ? community.returning : null,
    "Check-in reward ID": checkins?.reward_id, "Check-in participants": checkins?.participants,
    "Repeat check-ins": checkins?.repeat_participants, "Beyond check-in": checkins?.also_redeemed,
    "Excluded from activity": community.excluded_from_activity,
  });
  for (const s of streams) append({
    Type: "Stream", ID: s.session_id, "Start UTC": s.started_at, "End UTC": s.ended_at,
    Redemptions: s.total_events, "Unique redeemers": s.unique_viewers,
  });
  for (const r of rewards) append({
    Type: "Reward", ID: r.reward_id, Reward: r.reward_title, "Previous titles": r.previous_titles.join(" | "),
    Redemptions: r.total_events, "Unique redeemers": r.unique_viewers, "Repeat redeemers": r.repeat_viewers,
  });
  const titles = new Map(rewards.map(r => [r.reward_id, r.reward_title]));
  for (const pair of community.overlap) append({
    Type: "Overlap", ID: pair.reward_a, Reward: titles.get(pair.reward_a), "Second reward ID": pair.reward_b,
    "Second reward": titles.get(pair.reward_b), "Unique redeemers": pair.unique_viewers,
  });
  for (const bin of community.activity) append({
    Type: "Activity", "Elapsed minute": bin.minute, Redemptions: bin.total_events, "Unique redeemers": bin.unique_viewers,
  });
  return lines.join("\r\n") + "\r\n";
}
