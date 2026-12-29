import { useState } from "react";
import {
  Box, Button, Paper, Stack, Tab, Table, TableBody, TableCell, TableHead, TableRow, Tabs, Typography,
} from "@mui/material";
import { activityHours, numberLabel } from "../lib/analytics";
import type { Report, RewardRow } from "../lib/analytics";
import { communityInsights, elapsedTime } from "../lib/communityInsights";
import type { Community } from "../lib/communityInsights";

function rewardLabel(rewards: RewardRow[], id: string) {
  const title = rewards.find(r => r.reward_id === id)?.reward_title;
  if (!title) return id;
  return rewards.some(r => r.reward_title === title && r.reward_id !== id) ? title + " (" + id + ")" : title;
}

function Redeemers({ report, allTime }: { report: Report; allTime: boolean }) {
  const { first_time, returning, checkins } = report.community;
  const known = report.summary.unique_viewers;
  const facts = communityInsights(report);
  return (
    <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr", md: facts.length ? "1fr 1fr 1fr" : "1fr 1fr" },
      gap: { xs: 2, sm: 3 }, overflowWrap: "anywhere" }}>
      <Stack spacing={1}>
        <Typography component="h4" variant="subtitle2">Known redeemers</Typography>
        {!known ? (
          <Typography variant="body2" color="text.secondary">No redeemers with a recorded viewer ID in this selection.</Typography>
        ) : allTime ? (
          <>
            <Typography sx={{ fontSize: 23, fontWeight: 700, color: "#b8afff" }}>{numberLabel(known)}</Typography>
            <Typography variant="body2" color="text.secondary">
              Choose a date range or a stream to compare first-time and returning redeemers.
            </Typography>
          </>
        ) : (
          <>
            <Box sx={{ display: "flex", justifyContent: "space-between", gap: 1 }}>
              {([["First-time", first_time, "#b8afff"], ["Returning", returning, "#ff9fdd"]] as const).map(([label, count, color]) => (
                <Box key={label}>
                  <Typography sx={{ fontSize: 23, fontWeight: 700, color }}>{numberLabel(count)}</Typography>
                  <Typography variant="body2">{label}</Typography>
                </Box>
              ))}
            </Box>
            <Box aria-hidden sx={{ height: 9, bgcolor: "#ff7dd1", borderRadius: 4, overflow: "hidden" }}>
              <Box sx={{ height: "100%", bgcolor: "#9485ff", width: (first_time / known * 100) + "%" }} />
            </Box>
            <Typography variant="body2" color="text.secondary">
              Returning redeemers had a saved redemption here before this selection began.
            </Typography>
          </>
        )}
      </Stack>
      <Stack spacing={1}>
        <Typography component="h4" variant="subtitle2">
          Check-ins{checkins?.participants ? " · " + rewardLabel(report.rewards, checkins.reward_id) : ""}
        </Typography>
        {!checkins ? (
          <Typography variant="body2" color="text.secondary">Choose a check-in reward in Settings to track check-in participation.</Typography>
        ) : !checkins.participants ? (
          <Typography variant="body2" color="text.secondary">No known participants checked in on a recorded stream in this selection.</Typography>
        ) : (
          <>
            {([["Participants", checkins.participants], ["Repeat check-ins", checkins.repeat_participants],
              ["Beyond check-in", checkins.also_redeemed]] as const).map(([label, value]) => (
              <Box key={label} sx={{ display: "flex", justifyContent: "space-between", gap: 1 }}>
                <Typography variant="body2">{label}</Typography><strong>{numberLabel(value)}</strong>
              </Box>
            ))}
            <Typography variant="body2" color="text.secondary">
              Repeat participants checked in on an earlier stream. Beyond check-in counts people who also used another reward in the same stream.
            </Typography>
          </>
        )}
      </Stack>
      {facts.length > 0 && (
        <Box sx={{ gridColumn: { sm: "1 / -1", md: "auto" } }}>
          <Typography component="h4" variant="subtitle2">Highlights</Typography>
          <Box component="ul" sx={{ m: 0, pl: 2, "& li::marker": { color: "#ff7dd1" } }}>
            {facts.map(fact => <Typography key={fact} variant="body2" component="li" sx={{ mt: 1 }}>{fact}</Typography>)}
          </Box>
        </Box>
      )}
    </Box>
  );
}

function RewardOverlap({ report }: { report: Report }) {
  const { overlap } = report.community;
  if (!overlap.length) return <Typography variant="body2">No known redeemer used two different rewards in this selection.</Typography>;
  return (
    <>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
        The most common reward pairs, ranked by how many people used both during this selection.
      </Typography>
      <Table size="small" aria-label="Reward overlap"
        sx={{ tableLayout: "fixed", "& td, & th": { px: 0.75, py: 1, fontSize: 13, overflowWrap: "anywhere" } }}>
        <TableHead>
          <TableRow>
            <TableCell>Reward</TableCell><TableCell>Also redeemed</TableCell>
            <TableCell align="right" sx={{ width: { xs: 68, sm: 160 } }}>People</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {overlap.map(pair => (
            <TableRow key={pair.reward_a + ":" + pair.reward_b}>
              <TableCell>{rewardLabel(report.rewards, pair.reward_a)}</TableCell>
              <TableCell>{rewardLabel(report.rewards, pair.reward_b)}</TableCell>
              <TableCell align="right" sx={{ fontWeight: 700 }}>{numberLabel(pair.unique_viewers)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </>
  );
}

function LiveActivity({ community }: { community: Community }) {
  const [page, setPage] = useState(0);
  const hours = activityHours(community.activity);
  const size = 6;
  const offset = Math.max(0, Math.min(page, Math.ceil(hours.length / size) - 1)) * size;
  const peak = community.activity.reduce((max, bin) => Math.max(max, bin.total_events), 1);
  const quarters = [0, 15, 30, 45];
  return (
    <Stack spacing={1.25}>
      <Typography variant="body2" color="text.secondary">
        Each row shows an hour of live time since stream start, combined across streams. Reconnect gaps and hours without activity are skipped.
      </Typography>
      {hours.length === 0 ? <Typography variant="body2">No redemptions with recorded live timing in this selection.</Typography> : (
        <>
          <Typography variant="body2">
            Each 15-minute interval shows <strong>redemptions</strong> in bold and unique redeemers in regular text.
            Brighter cells mean more redemptions.
          </Typography>
          <Table size="small" aria-label="Live activity heatmap"
            sx={{ tableLayout: "fixed", "& th, & td": { py: 0.5, px: 0.25, textAlign: "center", border: 0, fontSize: 12, overflowWrap: "anywhere" } }}>
            <TableHead>
              <TableRow>
                <TableCell>Elapsed</TableCell>
                {quarters.map(min => <TableCell key={min}>+{min} min</TableCell>)}
              </TableRow>
            </TableHead>
            <TableBody>
              {hours.slice(offset, offset + size).map(([start, bins]) => (
                <TableRow key={start}>
                  <TableCell component="th" scope="row">{elapsedTime(start)}</TableCell>
                  {quarters.map(min => {
                    const bin = bins.get(start + min);
                    const span = elapsedTime(start + min) + "–" + elapsedTime(start + min + 15);
                    const counts = bin ? numberLabel(bin.total_events) + " redemptions, " + numberLabel(bin.unique_viewers) + " unique redeemers" : "No recorded redemptions";
                    const description = span + " elapsed, " + counts;
                    return (
                      <TableCell key={min} aria-label={description} title={description}>
                        <Box sx={{ px: { xs: 0.25, sm: 1 }, py: 1, borderRadius: 0.65, bgcolor: bin
                          ? "rgba(128, 82, 231, " + (0.23 + 0.64 * Math.sqrt(bin.total_events / peak)) + ")"
                          : "rgba(255,255,255,.04)" }}>
                          {bin ? <>
                            <strong>{numberLabel(bin.total_events)}</strong>
                            <Box component="span" sx={{ display: { xs: "none", sm: "inline" } }}> / </Box>
                            <Box component="span" sx={{ display: { xs: "block", sm: "inline" } }}>{numberLabel(bin.unique_viewers)}</Box>
                          </> : "—"}
                        </Box>
                      </TableCell>
                    );
                  })}
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {hours.length > size && (
            <Box sx={{ display: "flex", justifyContent: "center", alignItems: "center", flexWrap: "wrap", gap: 1 }}>
              <Button size="small" disabled={!offset} onClick={() => setPage(offset / size - 1)}>Earlier hours</Button>
              <Typography variant="caption">{offset + 1}–{Math.min(offset + size, hours.length)} of {hours.length}</Typography>
              <Button size="small" disabled={offset + size >= hours.length} onClick={() => setPage(offset / size + 1)}>Later hours</Button>
            </Box>
          )}
        </>
      )}
      {community.excluded_from_activity > 0 && (
        <Typography variant="body2" color="text.secondary">
          Excluded from the heatmap only · {numberLabel(community.excluded_from_activity)} events without a stream link or a confirmed live interval.
        </Typography>
      )}
    </Stack>
  );
}

const tabs = ["Redeemers", "Reward overlap", "Activity heatmap", "Compare streams"];

export default function CommunityPanel({ report, allTime, children }: {
  report: Report; allTime: boolean; children: React.ReactNode;
}) {
  const [tab, setTab] = useState(0);
  return (
    <Paper component="section" aria-labelledby="community-title" className="report-card" variant="outlined"
      sx={{ minWidth: 0, p: { xs: 1.75, sm: 2.75 } }}>
      <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 1.5, mb: 2 }}>
        <Typography variant="h6" component="h3" id="community-title">Community</Typography>
        <Tabs aria-label="Community view" value={tab} onChange={(_, value) => setTab(value)}
          sx={{ minHeight: 0, width: { xs: "100%", sm: "auto" }, "& .MuiTabs-indicator": { display: "none" },
            "& .MuiTabs-list": { display: { xs: "grid", sm: "flex" }, gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 0.5 } }}>
          {tabs.map((name, index) => (
            <Tab key={name} id={"community-tab-" + index} aria-controls={"community-panel-" + index} label={name}
              sx={{ minWidth: 0, minHeight: 38, borderRadius: 1, px: 1.25, py: 0.75, fontSize: 13,
                "&.Mui-selected": { bgcolor: "rgba(148,133,255,.18)", color: "#eee8ff" } }} />
          ))}
        </Tabs>
      </Box>
      {tabs.map((name, index) => (
        <Box key={name} role="tabpanel" tabIndex={0} hidden={index !== tab} aria-labelledby={"community-tab-" + index}
          id={"community-panel-" + index}>
          {tab === index && (index === 0 ? <Redeemers report={report} allTime={allTime} />
            : index === 1 ? <RewardOverlap report={report} />
            : index === 2 ? <LiveActivity community={report.community} /> : children)}
        </Box>
      ))}
    </Paper>
  );
}
