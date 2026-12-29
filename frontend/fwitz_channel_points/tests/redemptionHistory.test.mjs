import assert from "node:assert/strict";
import test from "node:test";
import { historyQuery, historyTime, NO_FILTERS, sessionLabel } from "../src/lib/redemptionHistory.ts";

const past = { session_id: 1, started_at: "2026-03-08T04:30:00Z", ended_at: "2026-03-08T08:00:00Z" };
const live = { session_id: 2, started_at: "2026-03-09T02:00:00Z", ended_at: null, live: true };
const options = { sessions: [live, past], rewards: [], timezone: "America/New_York", timezone_source: "channel" };
const browser_timezone = "America/Denver";

test("missing offline notifications never turn historical streams into a live selection", () => {
  const orphan = { ...past, ended_at: null, live: false };
  const result = historyQuery({ ...NO_FILTERS, period: "live" }, { sessions: [orphan] }, browser_timezone);
  assert.match(result.message, /No active stream/);
  assert.match(sessionLabel(orphan, x => x), /End time unavailable/);
  assert.match(sessionLabel(live, x => x), /Live/);
});

function search(patch) {
  const { params } = historyQuery({ ...NO_FILTERS, ...patch }, options, browser_timezone);
  return Object.fromEntries(params);
}

test("literal text and selected viewer ID are mutually exclusive, and reward uses ID", () => {
  assert.deepEqual(search({ viewer: " watery_butter " }), { browser_timezone, period: "all", viewer: "watery_butter" });
  const viewer = { user_id: "42", user_name: "old_name" };
  const reward = { reward_id: "checkin", reward_title: "Check-in", previous_titles: ["Daily"] };
  assert.deepEqual(search({ viewer, reward, period: "live" }), {
    browser_timezone, viewer_id: "42", reward_id: "checkin", period: "session", session_id: "2",
  });
});

test("dates and sessions never leak into other periods", () => {
  const filters = { past, from: "2026-03-08", to: "2026-03-08" };
  assert.deepEqual(search({ ...filters, period: "past" }), { browser_timezone, period: "session", session_id: "1" });
  assert.deepEqual(search({ ...filters, period: "today" }), { browser_timezone, period: "today" });
  assert.deepEqual(search({ ...filters, period: "custom" }), {
    browser_timezone, period: "custom", from_date: filters.from, to_date: filters.to,
  });
});

test("a live analytics link stays pinned when a different session starts", () => {
  const pinned = { ...live, session_id: 23 };
  assert.equal(search({ period: "live", past: pinned }).session_id, "23");
});

test("incomplete, reversed and unavailable filters cannot query unfiltered history", () => {
  for (const patch of [
    { period: "past" }, { period: "live" }, { period: "custom", from: "2026-01-01" },
    { period: "custom", from: "2026-02-02", to: "2026-02-01" },
  ]) {
    const result = historyQuery({ ...NO_FILTERS, ...patch }, { ...options, sessions: [] }, browser_timezone);
    assert.ok(result.message);
    assert.equal(result.params, undefined);
  }
});

test("times use channel timezone across midnight, with an explicit UTC fallback", () => {
  const { formatter } = historyTime(options.timezone);
  const day = iso => formatter.formatToParts(new Date(iso)).find(p => p.type === "day").value;
  assert.equal(Number(day(past.started_at)), 7);
  assert.equal(Number(day(past.ended_at)), 8);
  const fallback = historyTime("Unavailable/Zone");
  assert.match(fallback.warning, /UTC/);
  assert.equal(fallback.formatter.resolvedOptions().timeZone, "UTC");
});
