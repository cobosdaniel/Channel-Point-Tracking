import assert from "node:assert/strict";
import test from "node:test";
import { communityInsights, elapsedTime } from "../src/lib/communityInsights.ts";

const report = {
  summary: { total_events: 14, unique_viewers: 6 },
  previous: { total_events: 7, unique_viewers: 5 },
  rewards: [{ reward_id: "r", reward_title: "Hydrate", total_events: 8, unique_viewers: 4, repeat_viewers: 2 }],
  community: {
    first_time: 2, returning: 4, excluded_from_activity: 1, overlap: [],
    checkins: { reward_id: "check", participants: 5, repeat_participants: 1, also_redeemed: 3 },
    activity: [
      { minute: 0, total_events: 4, unique_viewers: 2 },
      { minute: 75, total_events: 9, unique_viewers: 6 },
    ],
  },
};

test("facts are short, scoped to the selection and use elapsed time", () => {
  const facts = communityInsights(report);
  assert.equal(facts.length, 3);
  assert.match(facts[0], /1 more known redeemer than/);
  assert.match(facts[1], /3 of 5 .*same broadcast/);
  assert.match(facts[2], /1:15–1:30.*9 redemptions/);
  assert.equal(elapsedTime(1500), "25:00");
});

test("no fabricated peak on ties, unconfigured check-ins, or empty history", () => {
  const community = { ...report.community, checkins: null,
    activity: report.community.activity.map(row => ({ ...row, total_events: 6 })) };
  assert.deepEqual(communityInsights({ ...report, previous: null, community }),
    ["2 people redeemed “Hydrate” more than once."]);
  assert.deepEqual(communityInsights({ ...report, summary: { total_events: 0, unique_viewers: 0 } }), []);
});

test("two rewards with the same title are disambiguated by ID", () => {
  const rewards = [...report.rewards, { ...report.rewards[0], reward_id: "other", repeat_viewers: 3 }];
  const facts = communityInsights({ ...report, previous: null, rewards });
  assert.match(facts.at(-1), /3 people.*Hydrate \(other\)/);
});

test("all-time history does not imply everyone is new", () => {
  const facts = communityInsights({
    ...report, previous: null,
    community: { ...report.community, first_time: 6, returning: 0, activity: [], checkins: null },
    rewards: [
      { ...report.rewards[0], repeat_viewers: 0 },
      { ...report.rewards[0], reward_id: "x", reward_title: "Check", unique_viewers: 2, repeat_viewers: 0 },
    ],
  });
  assert.deepEqual(facts, ["4 of 6 known redeemers used “Hydrate”, more than any other reward."]);
});
