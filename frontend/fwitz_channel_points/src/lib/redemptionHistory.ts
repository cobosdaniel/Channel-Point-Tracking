export type Viewer = { user_id: string; user_name: string };
export type ViewerRow = Viewer & { count: number; last_redeemed_at: string };
export type EventRow = {
  user_id: string | null;
  user_name: string;
  event_id: string;
  reward_title: string;
  redeemed_at: string;
  status: string | null;
};
type Zone = { timezone: string; timezone_source: "channel" | "browser" | "utc" };
export type HistoryPage = Zone & {
  rows: (ViewerRow | EventRow)[];
  total_events: number;
  unique_viewers: number;
  events_without_viewer_id: number;
  offset: number;
  limit: number;
  snapshot: string;
};
export type Session = { session_id: number; started_at: string; ended_at: string | null; live?: boolean };

export function sessionLabel(session: Session, format: (iso: string) => string) {
  const end = session.ended_at ? format(session.ended_at) : session.live ? "Live" : "End time unavailable";
  return format(session.started_at) + " – " + end;
}
export type Reward = { reward_id: string; reward_title: string; previous_titles: string[] };
export type HistoryOptions = Zone & { sessions: Session[]; rewards: Reward[] };
export type HistoryView = "viewers" | "redemptions";

export type Filters = {
  viewer: Viewer | string;
  reward: Reward | null;
  period: "all" | "today" | "custom" | "live" | "past";
  past: Session | null;
  from: string;
  to: string;
};

export const NO_FILTERS: Filters = {
  viewer: "", reward: null, period: "all", past: null, from: "", to: "",
};

export function historyTime(timeZone: string) {
  const settings = { dateStyle: "medium", timeStyle: "medium" } as const;
  try {
    return { formatter: new Intl.DateTimeFormat(undefined, { ...settings, timeZone }) };
  } catch {
    // Older browsers can lag behind the timezone database used by the server.
    return {
      formatter: new Intl.DateTimeFormat(undefined, { ...settings, timeZone: "UTC" }),
      warning: `Your browser cannot display ${timeZone}. Times are shown in UTC. Date filters still use ${timeZone}.`,
    };
  }
}

// Send local dates unchanged. The server applies the channel's timezone and DST.
export function historyQuery(filters: Filters, options: HistoryOptions, browserZone: string) {
  const { viewer, reward, period, past, from, to } = filters;
  const params = new URLSearchParams({ browser_timezone: browserZone, period });
  if (typeof viewer !== "string") params.set("viewer_id", viewer.user_id);
  else if (viewer.trim()) params.set("viewer", viewer.trim());
  if (reward) params.set("reward_id", reward.reward_id);
  if (period === "custom") {
    if (!from || !to) return { message: "Choose a start and end date." };
    if ([from, to].some(date => date.length !== 10 || date < "1001-01-01" || date > "9998-12-31")) {
      return { message: "Choose dates between the years 1001 and 9998." };
    }
    if (from > to) return { message: "The end date must be on or after the start date." };
    params.set("from_date", from);
    params.set("to_date", to);
  }
  if (period === "live" || period === "past") {
    // A drill-down from Analytics must keep its session even if the stream ends.
    const session = period === "live" ? (past ?? options.sessions.find(s => s.live)) : past;
    if (!session) {
      if (period === "live") return { message: "No active stream. Choose a past stream or refresh when live." };
      return { message: options.sessions.some(s => !s.live) ? "Choose a past stream." : "No past streams recorded." };
    }
    params.set("period", "session");
    params.set("session_id", String(session.session_id));
  }
  return { params };
}
