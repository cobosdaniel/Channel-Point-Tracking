import assert from "node:assert/strict";
import test from "node:test";
import {
  activityHours, analyticsCsv, analyticsQuery, audienceLabel, categoryLabel, comparison, coverageLabel,
  drilldown, durationLabel, INITIAL_RANGE, previousDates,
} from "../src/lib/analytics.ts";

const tz = "America/Los_Angeles";
const stream = {
  session_id: 44, started_at: "2026-03-08T07:00:00Z", ended_at: "2026-03-08T11:00:00Z",
  total_events: 14, unique_viewers: 8,
};
const reward = {
  reward_id: "retired", reward_title: "Check, \"in\"", previous_titles: ["Daily check-in"],
  total_events: 10, unique_viewers: 1, repeat_viewers: 1,
};
const missing = {
  live_seconds: 60, coverage_pct: 0, observed_seconds: 0, viewer_hours: 0, average_viewers: null,
  peak_viewers: null, observed_events: 0, events_per_100_viewer_hours: null,
};
const report = {
  audience: { ...missing, unobserved_events: 15, uncertain_streams: 0, streams: [], categories: [], trend: [] },
  spend: { known_points: null, priced_events: 0, unknown_events: 15, streams: [], rewards: [] },
  summary: { total_events: 15, unique_viewers: 9, events_without_viewer_id: 0, stream_count: 1,
    linked_events: 14, unlinked_events: 1 },
  streams: [stream], rewards: [reward],
  community: {
    first_time: 5, returning: 4, checkins: null, overlap: [], activity: [], excluded_from_activity: 15,
  },
  timezone: tz, from_date: "2026-03-07", to_date: "2026-03-08", snapshot: "2026-03-09T00:00:00Z",
};

test("one shared period sends only the relevant dates or stream ID", () => {
  const search = patch => Object.fromEntries(analyticsQuery({ ...INITIAL_RANGE, ...patch }, tz).params);
  const values = { session: stream, from: report.from_date, to: report.to_date };
  assert.deepEqual(search(values), { period: "30d", browser_timezone: tz });
  assert.deepEqual(search({ ...values, period: "session" }), {
    period: "session", browser_timezone: tz, session_id: "44",
  });
  assert.deepEqual(search({ ...values, period: "custom" }), {
    period: "custom", browser_timezone: tz, from_date: report.from_date, to_date: report.to_date,
  });
});

test("incomplete or reversed ranges never issue unfiltered requests", () => {
  for (const patch of [
    { period: "custom", from: "2026-01-01" }, { period: "session" },
    { period: "custom", from: "2026-01-02", to: "2026-01-01" },
  ]) {
    const result = analyticsQuery({ ...INITIAL_RANGE, ...patch }, tz);
    assert.ok(result.message);
    assert.equal(result.params, undefined);
  }
});

test("reward drilldowns retain resolved days, while streams always open their whole session", () => {
  assert.deepEqual(drilldown(report, null, reward), {
    viewer: "", reward, period: "custom", past: null, from: report.from_date, to: report.to_date,
  });
  assert.deepEqual(drilldown(report, stream), {
    viewer: "", reward: null, period: "past", past: stream, from: "", to: "",
  });
  const live = { ...stream, ended_at: null, live: true };
  assert.deepEqual(drilldown(report, live, reward), {
    viewer: "", reward, period: "live", past: live, from: "", to: "",
  });
  assert.equal(drilldown({ ...report, from_date: null, to_date: null }, null, reward).period, "all");
});

test("previous inclusive date ranges span midnight, DST transitions and leap day", () => {
  assert.deepEqual(previousDates("2026-03-07", "2026-03-08"), ["2026-03-05", "2026-03-06"]);
  assert.deepEqual(previousDates("2026-11-01", "2026-11-07"), ["2026-10-25", "2026-10-31"]);
  assert.deepEqual(previousDates("2024-03-01", "2024-03-01"), ["2024-02-29", "2024-02-29"]);
});

test("comparisons show absolute additions for a zero baseline and percentages otherwise", () => {
  assert.equal(comparison(3, 0), "+3");
  assert.equal(comparison(5, 4), "+25%");
  assert.equal(comparison(0, 4), "−100%");
  assert.equal(comparison(0, 0), "No change");
});

test("CSV contains complete aggregates beyond visible chart pages, escaped titles and safe formula text", () => {
  const streams = Array.from({ length: 60 }, (_, i) => ({ ...stream, session_id: i + 1 }));
  const rewards = [
    ...Array.from({ length: 8 }, (_, i) => ({ ...reward, reward_id: "reward-" + i })),
    { ...reward, reward_title: " =SUM(1,2)", previous_titles: ["@name"] },
  ];
  const csv = analyticsCsv({ ...report, streams, rewards }, null);
  const lines = csv.trimEnd().split("\r\n");
  assert.equal(lines.length, 71);
  assert.match(lines[1], /^"Summary"/);
  assert.match(lines[61], /^"Stream","60"/);
  assert.match(lines[62], /"Check, ""in"""/);
  assert.match(lines.at(-1), /"' =SUM\(1,2\)","'@name"/);
  for (const line of lines) assert.equal(line.match(/"(?:[^"]|"")*"/g).length, 43);
  assert.match(analyticsCsv(report, stream), /"America\/Los_Angeles","44","2026-03-09T00:00:00Z"/);
});

test("heatmap groups only active hours and preserves sparse intervals", () => {
  const bins = [60000015, 45, 0, 60].map(minute => ({ minute, total_events: 8, unique_viewers: 3 }));
  const hours = activityHours(bins);
  assert.deepEqual(hours.map(([minute]) => minute), [0, 60, 60000000]);
  assert.equal(hours[0][1].get(15), undefined);
  assert.equal(hours[0][1].get(45).total_events, 8);
  assert.equal(hours[2][1].get(60000015).unique_viewers, 3);
  assert.deepEqual(activityHours([]), []);
});

function csvRows(source, session = null) {
  const [columns, ...rows] = analyticsCsv(source, session).trimEnd().split("\r\n").map(line =>
    line.match(/"(?:[^"]|"")*"/g).map(field => field.slice(1, -1).replaceAll('""', '"')));
  return rows.map(row => Object.fromEntries(columns.map((key, index) => [key, row[index]])));
}

test("CSV includes all activity bins, pairs, check-ins and per-reward repeat counts", () => {
  const data = {
    ...report,
    rewards: [reward, { ...reward, reward_id: "water", reward_title: "Hydrate" }],
    community: {
      ...report.community,
      checkins: { reward_id: "retired", participants: 4, repeat_participants: 2, also_redeemed: 1 },
      overlap: [{ reward_a: "retired", reward_b: "water", unique_viewers: 1 }],
      activity: Array.from({ length: 10 }, (_, i) => ({ minute: i * 60, total_events: 1, unique_viewers: 1 })),
      excluded_from_activity: 5,
    },
  };
  const rows = csvRows(data);
  assert.equal(rows[0]["First-time redeemers"], "5");
  assert.equal(rows[0]["Returning redeemers"], "4");
  assert.equal(rows[0]["Check-in participants"], "4");
  assert.equal(rows[0]["Repeat check-ins"], "2");
  assert.equal(rows[0]["Beyond check-in"], "1");
  assert.equal(rows[0]["Excluded from activity"], "5");
  assert.equal(rows[2]["Repeat redeemers"], "1");
  assert.equal(rows[4].Type, "Overlap");
  assert.equal(rows[4].Reward, reward.reward_title);
  assert.equal(rows[4]["Second reward"], "Hydrate");
  assert.equal(rows.filter(row => row.Type === "Activity").length, 10);
  assert.equal(rows.at(-1)["Elapsed minute"], "540");
  assert.equal(rows.at(-1)["Unique redeemers"], "1");
});

test("CSV leaves unconfigured check-ins and non-comparable all-time counts blank", () => {
  const data = { ...report, from_date: null, to_date: null };
  const [all] = csvRows(data);
  assert.equal(all["First-time redeemers"], "");
  assert.equal(all["Returning redeemers"], "");
  assert.equal(all["Check-in participants"], "");
  assert.equal(csvRows(data, stream)[0]["First-time redeemers"], "5");
});

test("audience labels distinguish missing samples, observed zero, and very small nonzero values", () => {
  assert.equal(audienceLabel(null), "—");
  assert.equal(audienceLabel(0), "0");
  assert.equal(audienceLabel(0.001), "<0.01");
  assert.equal(coverageLabel(null), "—");
  assert.equal(coverageLabel(0), "0%");
  assert.equal(coverageLabel(99.999), ">99.99%");
  assert.equal(coverageLabel(100), "100%");
  assert.equal(durationLabel(0.4), "<1s");
  assert.equal(durationLabel(119.99), "2m");
  assert.equal(durationLabel(3661.1), "1h 1m 1s");
  assert.equal(categoryLabel({ game_id: "12", game_name: null }), "Category 12");
  assert.equal(categoryLabel({ game_id: null, game_name: null }), "Unknown category");
});

test("CSV keeps measured zero and gaps distinct, and exports recorded prices and all categories and intervals", () => {
  const zero = { ...missing, observed_seconds: 60, coverage_pct: 100, average_viewers: 0, peak_viewers: 0 };
  const sampled = { ...zero, observed_events: 2, viewer_hours: 1, average_viewers: 60, peak_viewers: 60,
    events_per_100_viewer_hours: 200 };
  const audience = {
    ...report.audience, ...sampled, live_seconds: 120, coverage_pct: 50, unobserved_events: 13,
    streams: [{ ...sampled, session_id: 44 }],
    categories: [{ ...sampled, game_name: "=1+2", game_id: "123" }, { ...zero, game_name: null, game_id: null }],
    trend: [missing, zero, sampled].map((bin, i) => ({ ...bin, session_id: 44,
      started_at: "2026-03-08T07:0" + i + ":00Z", ended_at: "2026-03-08T07:0" + (i + 1) + ":00Z" })),
  };
  const spend = {
    known_points: 300, priced_events: 2, unknown_events: 13,
    streams: [{ session_id: 44, known_points: 0, priced_events: 1, unknown_events: 13 }],
    rewards: [{ reward_id: "retired", known_points: null, priced_events: 0, unknown_events: 10 }],
  };
  const rows = csvRows({ ...report, audience, spend });
  assert.equal(rows[0]["Known points spent"], "300");
  assert.equal(rows[0]["Unknown prices"], "13");
  assert.equal(rows[0]["Redemptions per 100 viewer-hours"], "200");
  assert.equal(rows[0]["Coverage %"], "50");
  assert.equal(rows[0]["Redemptions per observed hour"], "120");
  assert.equal(rows[0]["Unobserved redemptions"], "13");
  assert.equal(rows[1]["Known points spent"], "0");
  assert.equal(rows[1]["Peak viewers"], "60");
  assert.equal(rows[2]["Known points spent"], "");
  assert.equal(rows[2]["Unknown prices"], "10");
  assert.deepEqual(rows.filter(r => r.Type === "Category").map(r => r.Category), ["'=1+2", "Unknown category"]);
  const trend = rows.filter(r => r.Type === "Audience interval");
  assert.deepEqual(trend.map(r => r["Average viewers"]), ["", "0", "60"]);
  assert.deepEqual(trend.map(r => r["Viewer-hours"]), ["", "0", "1"]);
  assert.deepEqual(trend.map(r => r["Observed redemptions"]), ["", "0", "2"]);
  assert.deepEqual(trend.map(r => r["Redemptions per 100 viewer-hours"]), ["", "", "200"]);
  assert.deepEqual(trend.map(r => r["Redemptions per observed hour"]), ["", "0", "120"]);
  assert.equal(trend[2].ID, "44");
});
