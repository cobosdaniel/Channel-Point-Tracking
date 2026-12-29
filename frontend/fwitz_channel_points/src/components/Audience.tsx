import { useState } from "react";
import {
  Box, Button, ButtonBase, Paper, Stack, Tab, Table, TableBody, TableCell, TableHead, TableRow, Tabs,
  Typography, useMediaQuery,
} from "@mui/material";
import { audienceLabel, categoryLabel, coverageLabel, durationLabel, numberLabel, redemptionsPerHour } from "../lib/analytics";
import type { Audience, Coverage, Report, Spend, Stream } from "../lib/analytics";

const colors = ["#a496ff", "#ff87d1"];
const row = { display: "flex", alignItems: "center", flexWrap: "wrap", gap: 1, justifyContent: "space-between" };
const cells = { tableLayout: "fixed", "& th, & td": { px: 0.6, py: 1, fontSize: 13, overflowWrap: "anywhere" } };
type ChartItem = {
  label: string;
  short: string;
  values: (number | null)[];
  detail: string;
  stream?: Stream;
  partial?: boolean;
};
type OpenStream = (stream: Stream) => void;

// Each lane has an independent zero baseline and scale. A hatched gap is different from a measured zero.
function Trend({ title, metrics, items, open }: {
  title: string; metrics: string[]; items: ChartItem[]; open?: OpenStream;
}) {
  const size = useMediaQuery("(max-width: 700px)") ? 5 : 12;
  const [page, setPage] = useState(0);
  const [index, setIndex] = useState<number>();
  const currentPage = Math.min(page, Math.max(0, Math.ceil(items.length / size) - 1));
  const end = items.length - currentPage * size;
  const first = Math.max(0, end - size);
  const rows = items.slice(first, end);
  const current = index != null && rows[index] ? rows[index] : rows[rows.length - 1];
  if (!current) return null;
  const maxima = metrics.map((_, lane) => items.reduce((max, r) => Math.max(max, r.values[lane] ?? 0), 0));
  const labels = (item: ChartItem) => metrics.map((metric, i) =>
    metric + " " + (item.values[i] == null ? "unknown" : audienceLabel(item.values[i])));
  function move(delta: number) {
    setIndex(undefined);
    setPage(currentPage + delta);
  }
  return (
    <Box role="group" aria-label={title}>
      <Box sx={{ ...row, mb: 1 }}>
        <Typography component="h4" variant="subtitle2">{title}</Typography>
        {items.length > size && (
          <Box sx={row}>
            <Button size="small" disabled={!first} onClick={() => move(1)}>Earlier</Button>
            <Typography variant="caption">{first + 1}–{end} of {items.length}</Typography>
            <Button size="small" disabled={!currentPage} onClick={() => move(-1)}>Later</Button>
          </Box>
        )}
      </Box>
      <Box sx={{ display: "flex", justifyContent: "space-evenly", gap: 0.5 }}>
        {rows.map((item, i) => (
          <ButtonBase key={i} aria-pressed={current === item}
            aria-label={[item.label, ...labels(item), item.detail].join(", ")}
            onClick={() => setIndex(i)} onFocus={() => setIndex(i)}
            sx={{ flex: 1, maxWidth: 150, minWidth: 0, py: 0.75, flexDirection: "column", gap: 0.75,
              borderRadius: 1, backgroundImage: item.partial ? "repeating-linear-gradient(135deg,#ffffff12 0 3px,transparent 3px 8px)" : undefined,
              bgcolor: item === current ? "rgba(197,188,255,.14)" : "transparent",
              "&:hover": { bgcolor: "rgba(197,188,255,.19)" } }}>
            {item.values.map((value, lane) => (
              <Box key={lane} sx={{ width: "100%", height: 61, display: "flex", justifyContent: "center",
                alignItems: "flex-end", borderBottom: "1px solid", borderColor: "divider", color: colors[lane], fontSize: 12 }}>
                {value == null ? (
                  <Box sx={{ width: "65%", height: "100%", display: "grid", placeItems: "center",
                    background: "repeating-linear-gradient(135deg,#ffffff0c 0 3px,transparent 3px 8px)" }}>—</Box>
                ) : value === 0 ? "0" : (
                  <Box sx={{ width: "62%", maxWidth: 45, minHeight: 2, height: (value / maxima[lane] * 100) + "%",
                    bgcolor: colors[lane], borderRadius: "4px 4px 0 0" }} />
                )}
              </Box>
            ))}
            <Typography variant="caption" sx={{ fontSize: 11, lineHeight: 1.25 }}>{item.short}</Typography>
          </ButtonBase>
        ))}
      </Box>
      <Box sx={{ ...row, mt: 1.25 }}>
        <Stack spacing={0.5}>
          <Typography variant="body2" sx={{ fontWeight: 600 }}>{current.label}</Typography>
          <Box sx={{ ...row, justifyContent: "flex-start", columnGap: 2 }}>
            {labels(current).map((label, i) => (
              <Typography key={i} variant="body2"><span style={{ color: colors[i] }}>●</span> {label}</Typography>
            ))}
          </Box>
          <Typography variant="caption" color="text.secondary">{current.detail}</Typography>
        </Stack>
        {open && current.stream && <Button size="small" variant="outlined" onClick={() => open(current.stream!)}>Open timeline</Button>}
      </Box>
    </Box>
  );
}

function measured(row?: Coverage) {
  return row?.observed_seconds ? [row.average_viewers, row.observed_events] : [null, null];
}

function intervalDetail(data?: Coverage) {
  if (!data?.live_seconds) return "Live duration unavailable";
  const rate = data.events_per_100_viewer_hours;
  return durationLabel(data.observed_seconds) + " observed of " + durationLabel(data.live_seconds) +
    " live · " + coverageLabel(data.coverage_pct) + " coverage" +
    (rate == null ? "" : " · " + audienceLabel(rate) + " redemptions per 100 viewer-hours");
}

function CoveragePanel({ report, zone, open }: { report: Report; zone: string; open: OpenStream }) {
  const a = report.audience;
  const single = report.streams.length === 1;
  const date = new Intl.DateTimeFormat(undefined, { timeZone: zone, dateStyle: "medium", timeStyle: "short" });
  const short = new Intl.DateTimeFormat(undefined, { timeZone: zone, month: "short", day: "numeric" });
  const time = new Intl.DateTimeFormat(undefined, { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const byId = new Map(a.streams.map(s => [s.session_id, s]));
  const items = single ? a.trend.map(t => ({
    label: date.format(new Date(t.started_at)) + " – " + date.format(new Date(t.ended_at)),
    partial: t.observed_seconds > 0 && t.observed_seconds < t.live_seconds,
    short: time.format(new Date(t.started_at)), values: measured(t), detail: intervalDetail(t),
  })) : [...report.streams].reverse().map(stream => {
    const sample = byId.get(stream.session_id);
    return {
      label: date.format(new Date(stream.started_at)), short: short.format(new Date(stream.started_at)), stream,
      values: measured(sample), detail: intervalDetail(sample),
      partial: !!sample?.observed_seconds && sample.observed_seconds < sample.live_seconds,
    };
  });
  return (
    <Stack spacing={1.5}>
      {a.observed_seconds ? (
        <>
          <Box sx={{ display: "grid", gridTemplateColumns: { xs: "repeat(2, minmax(0,1fr))", md: "repeat(5, 1fr)" }, gap: 1 }}>
            {[
              ["Coverage", coverageLabel(a.coverage_pct)], ["Average viewers", audienceLabel(a.average_viewers)],
              ["Peak viewers", audienceLabel(a.peak_viewers)], ["Viewer-hours", audienceLabel(a.viewer_hours)],
              ["Redemptions per 100 viewer-hours", audienceLabel(a.events_per_100_viewer_hours)],
            ].map(([label, value]) => (
              <Box key={label}>
                <Typography sx={{ fontWeight: 700, fontSize: 22, overflowWrap: "anywhere" }}>{value}</Typography>
                <Typography variant="body2" color="text.secondary">{label}</Typography>
              </Box>
            ))}
          </Box>
          <Typography variant="body2" color="text.secondary">
            {durationLabel(a.observed_seconds)} observed of {durationLabel(a.live_seconds)} confirmed live time.
            {a.observed_seconds < a.live_seconds && " Missing samples for " + durationLabel(a.live_seconds - a.observed_seconds) + "."}
            {" "}{numberLabel(a.observed_events)} {a.observed_events === 1 ? "redemption" : "redemptions"} during the same observed intervals.
            {a.events_per_100_viewer_hours == null && " A rate needs positive viewer-hours."}
          </Typography>
          <Trend title={single ? "Audience timeline" : "Audience by stream"} items={items}
            metrics={["Average viewers", "Observed redemptions"]} open={open} />
          <Typography variant="body2" color="text.secondary">
            {single ? "Select a 15-minute interval for details." : "Select a stream and open its timeline for 15-minute intervals."}
            {" "}The two rows use separate scales. Stripes mark partial or missing observations.
            {report.sessions.length > 1 && " Use Compare streams under Community for side-by-side rates."}
          </Typography>
        </>
      ) : (
        <Typography variant="body2" color="text.secondary">
          No viewer samples for this selection. {a.live_seconds > 0 && durationLabel(a.live_seconds) + " of confirmed live time had no observations. "}
          Older streams can still show redemptions and saved prices.
        </Typography>
      )}
      {(a.unobserved_events > 0 || a.uncertain_streams > 0) && (
        <Typography variant="body2" color="text.secondary">
          {a.unobserved_events > 0 && <>{numberLabel(a.unobserved_events)} {a.unobserved_events === 1 ? "redemption" : "redemptions"} outside observed intervals. </>}
          {a.uncertain_streams > 0 && <>Streams with uncertain timing · {numberLabel(a.uncertain_streams)}.</>}
        </Typography>
      )}
    </Stack>
  );
}

function Bar({ value, max }: { value: number | null; max: number }) {
  return (
    <Box aria-hidden sx={{ mt: 0.75, height: 6, borderRadius: 4, bgcolor: "#ffffff12" }}>
      {value != null && max > 0 && <Box sx={{ width: value / max * 100 + "%", height: "100%", borderRadius: 4,
        background: "linear-gradient(90deg, #806cff, #cd9aff)" }} />}
    </Box>
  );
}

type BreakdownRow = {
  id: string;
  name: string;
  note?: string;
  amount: number | null;
  values: (number | null)[];
};

function BreakdownTable({ title, headings, rows }: { title: string; headings: string[]; rows: BreakdownRow[] }) {
  const compact = useMediaQuery("(max-width: 820px)");
  return (
    <Table size="small" aria-label={title} sx={cells}>
      {!compact && (
        <TableHead>
          <TableRow>
            {headings.map((label, i) => (
              <TableCell key={label} align={i ? "right" : "left"} sx={{ width: i ? undefined : "28%" }}>{label}</TableCell>
            ))}
          </TableRow>
        </TableHead>
      )}
      <TableBody>
        {rows.map(r => (
          <TableRow key={r.id}>
            <TableCell component={compact ? "td" : "th"} scope={compact ? undefined : "row"}>
              <strong>{r.name}</strong>
              {r.note && <Typography component="div" variant="caption" color="text.secondary">{r.note}</Typography>}
              <Bar value={r.amount} max={rows[0].amount ?? 0} />
              {compact && (
                <Box component="dl" sx={{ m: 0, mt: 1 }}>
                  {r.values.map((value, i) => (
                    <Box component="div" key={headings[i + 1]} sx={{ ...row, py: 0.25 }}>
                      <Box component="dt" sx={{ color: "text.secondary" }}>{headings[i + 1]}</Box>
                      <Box component="dd" sx={{ m: 0, fontWeight: 600 }}>{audienceLabel(value)}</Box>
                    </Box>
                  ))}
                </Box>
              )}
            </TableCell>
            {!compact && r.values.map((value, i) => (
              <TableCell key={headings[i + 1]} align="right">{audienceLabel(value)}</TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Categories({ audience }: { audience: Audience }) {
  const [expanded, setExpanded] = useState(false);
  const categories = [...audience.categories].sort((a, b) => b.viewer_hours - a.viewer_hours);
  if (!categories.length) return <Typography variant="body2" color="text.secondary">No observed category intervals in this selection.</Typography>;
  return (
    <>
      <Typography variant="body2" color="text.secondary">
        Categories use only sampled time. Unknown category includes observations without a category ID. Missing intervals are excluded.
      </Typography>
      <BreakdownTable title="Category performance"
        headings={["Category", "Average viewers", "Viewer-hours", "Redemptions", "Redemptions per observed hour", "Per 100 viewer-hours"]}
        rows={(expanded ? categories : categories.slice(0, 6)).map(c => ({
          id: c.game_id ?? "unknown", name: categoryLabel(c), amount: c.viewer_hours,
          note: durationLabel(c.observed_seconds) + " observed",
          values: [c.average_viewers, c.viewer_hours, c.observed_events, redemptionsPerHour(c), c.events_per_100_viewer_hours],
        }))} />
      {categories.length > 6 && <Button onClick={() => setExpanded(!expanded)}>{expanded ? "Show fewer categories" : "Show all categories"}</Button>}
    </>
  );
}

function priceDetail(spend?: Spend) {
  if (!spend) return "Price unavailable";
  const prices = (n: number, label: string) => numberLabel(n) + " " + label + (n === 1 ? " price" : " prices");
  return prices(spend.priced_events, "known") + " · " + prices(spend.unknown_events, "unknown");
}

function Points({ report, zone }: { report: Report; zone: string }) {
  const [expanded, setExpanded] = useState(false);
  const { spend } = report;
  const date = new Intl.DateTimeFormat(undefined, { timeZone: zone, dateStyle: "medium", timeStyle: "short" });
  const short = new Intl.DateTimeFormat(undefined, { timeZone: zone, month: "short", day: "numeric" });
  const byId = new Map(spend.streams.map(s => [s.session_id, s]));
  const items = [...report.streams].reverse().map(s => {
    const item = byId.get(s.session_id);
    return { label: date.format(new Date(s.started_at)), short: short.format(new Date(s.started_at)),
      values: [item?.known_points ?? null], detail: priceDetail(item) };
  });
  const titles = new Map(report.rewards.map(r => [r.reward_id, r.reward_title]));
  const counts = new Map<string, number>();
  for (const title of titles.values()) counts.set(title, (counts.get(title) ?? 0) + 1);
  const rewards = [...spend.rewards].sort((a, b) => (b.known_points ?? -1) - (a.known_points ?? -1));
  return (
    <Stack spacing={1.5}>
      <Box>
        <Typography sx={{ fontWeight: 700, fontSize: 22 }}>
          {spend.known_points == null ? "No saved prices" : numberLabel(spend.known_points) + " known points spent"}
        </Typography>
        <Typography variant="body2" color="text.secondary">
          {priceDetail(spend)}. Totals use prices saved at redemption, including unlinked events. Unknown prices stay out of the total.
        </Typography>
      </Box>
      {items.length > 0 && <Trend title="Points by stream" metrics={["Known points spent"]} items={items} />}
      {rewards.length > 0 && (
        <BreakdownTable title="Points by reward" headings={["Reward", "Known points", "Known prices", "Unknown prices"]}
          rows={(expanded ? rewards : rewards.slice(0, 6)).map(r => ({
            id: r.reward_id, name: titles.get(r.reward_id) ?? r.reward_id, amount: r.known_points,
            note: (counts.get(titles.get(r.reward_id) ?? "") ?? 0) > 1 ? "ID " + r.reward_id : undefined,
            values: [r.known_points, r.priced_events, r.unknown_events],
          }))} />
      )}
      {rewards.length > 6 && <Button onClick={() => setExpanded(!expanded)}>{expanded ? "Show fewer rewards" : "Show all rewards"}</Button>}
    </Stack>
  );
}

const tabs = ["Coverage", "Categories", "Points spent"];
export default function AudiencePanel({ report, zone, open, back }: {
  report: Report; zone: string; open: OpenStream; back?: () => void;
}) {
  const [tab, setTab] = useState(0);
  return (
    <Paper component="section" aria-labelledby="audience-title" className="report-card" variant="outlined"
      sx={{ minWidth: 0, p: { xs: 1.75, sm: 2.75 } }}>
      <Box sx={{ ...row, mb: 2 }}>
        <Box sx={row}>
          <Typography id="audience-title" component="h3" variant="h6" tabIndex={-1}
            sx={{ scrollMarginTop: { xs: 126, md: 92 } }}>Audience</Typography>
          {back && <Button size="small" onClick={back}>Back to date range</Button>}
        </Box>
        <Tabs value={tab} aria-label="Audience view" onChange={(_, value) => setTab(value)}
          sx={{ minHeight: 0, width: { xs: "100%", sm: "auto" }, "& .MuiTabs-indicator": { display: "none" } }}>
          {tabs.map((name, index) => (
            <Tab key={name} label={name} id={"audience-tab-" + index} aria-controls={"audience-panel-" + index}
              sx={{ fontSize: 13, py: 0.75, px: 1, minWidth: 0, flexShrink: 1, minHeight: 38, borderRadius: 1,
                "&.Mui-selected": { bgcolor: "rgba(148,133,255,.18)", color: "#eee8ff" } }} />
          ))}
        </Tabs>
      </Box>
      {tabs.map((name, index) => (
        <Box key={name} role="tabpanel" tabIndex={0} hidden={index !== tab}
          id={"audience-panel-" + index} aria-labelledby={"audience-tab-" + index}>
          {tab === index && (index === 0 ? <CoveragePanel report={report} zone={zone} open={open} />
            : index === 1 ? <Categories audience={report.audience} /> : <Points report={report} zone={zone} />)}
        </Box>
      ))}
    </Paper>
  );
}
