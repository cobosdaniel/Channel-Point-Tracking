export type ActivityBin = { minute: number; total_events: number; unique_viewers: number };
export type Community = {
  first_time: number;
  returning: number;
  checkins: null | {
    reward_id: string;
    participants: number;
    repeat_participants: number;
    also_redeemed: number;
  };
  overlap: { reward_a: string; reward_b: string; unique_viewers: number }[];
  activity: ActivityBin[];
  excluded_from_activity: number;
};

type Counts = { total_events: number; unique_viewers: number };
type InsightInput = {
  summary: Counts;
  previous: Counts | null;
  rewards: (Counts & { reward_id: string; reward_title: string; repeat_viewers: number })[];
  community: Community;
};

export function elapsedTime(minute: number) {
  return Math.floor(minute / 60) + ":" + String(minute % 60).padStart(2, "0");
}

// Only describe recorded behavior. Drops in tracked activity do not establish
// changes in audience size, reward availability or stream length.
export function communityInsights({ summary, previous, rewards, community }: InsightInput): string[] {
  if (!summary.total_events) return [];
  const facts: string[] = [];
  const count = (n: number) => n.toLocaleString();
  const { checkins, activity } = community;
  if (previous && previous.unique_viewers > 0 && previous.unique_viewers !== summary.unique_viewers) {
    const delta = summary.unique_viewers - previous.unique_viewers;
    const people = Math.abs(delta) === 1 ? "redeemer" : "redeemers";
    facts.push(`${count(Math.abs(delta))} ${delta > 0 ? "more" : "fewer"} known ${people} than in the previous period.`);
  }
  if (checkins && checkins.participants > 0) {
    if (checkins.participants === 1) {
      facts.push(checkins.also_redeemed
        ? "One person checked in and used another reward in the same broadcast."
        : "One person checked in. No other reward was recorded for them in that broadcast.");
    } else {
      facts.push(`${count(checkins.also_redeemed)} of ${count(checkins.participants)} check-in participants used another reward in the same broadcast.`);
    }
  }
  const busiest = activity.reduce<ActivityBin | undefined>((best, row) =>
    !best || row.total_events > best.total_events ? row : best, undefined);
  if (busiest && busiest.total_events > 1 && !activity.some(row =>
    row.minute !== busiest.minute && row.total_events === busiest.total_events)) {
    const span = elapsedTime(busiest.minute) + "–" + elapsedTime(busiest.minute + 15);
    facts.push(`The busiest interval was ${span} of elapsed live time, with ${count(busiest.total_events)} redemptions.`);
  }
  if (facts.length < 3) {
    const top = rewards.reduce<InsightInput["rewards"][number] | undefined>((best, row) =>
      row.repeat_viewers > (best?.repeat_viewers ?? 0) ? row : best, undefined);
    if (top) {
      const duplicate = rewards.some(r => r.reward_id !== top.reward_id && r.reward_title === top.reward_title);
      const title = duplicate ? top.reward_title + " (" + top.reward_id + ")" : top.reward_title;
      const people = top.repeat_viewers === 1 ? "person" : "people";
      facts.push(`${count(top.repeat_viewers)} ${people} redeemed “${title}” more than once.`);
    }
  }
  if (!facts.length && summary.unique_viewers && rewards.length > 1) {
    const reach = rewards.reduce((max, r) => Math.max(max, r.unique_viewers), 0);
    const leaders = rewards.filter(r => r.unique_viewers === reach);
    const title = leaders[0].reward_title;
    if (leaders.length === 1 && rewards.filter(r => r.reward_title === title).length === 1) {
      facts.push(`${count(reach)} of ${count(summary.unique_viewers)} known redeemers used “${title}”, more than any other reward.`);
    }
  }
  return facts;
}
