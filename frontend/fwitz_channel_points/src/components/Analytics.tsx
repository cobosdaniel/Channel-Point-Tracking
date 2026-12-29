import { useEffect, useRef, useState } from "react";
import {
  Alert, Autocomplete, Box, Button, ButtonBase, LinearProgress, Paper, Stack, Table, TableBody,
  TableCell, TableHead, TableRow, TextField,
  Typography, useMediaQuery,
} from "@mui/material";
import { filterButtonSx, theme } from "../theme";
import { apiFetch } from "../lib/apiFetch";
import {
  analyticsCsv, analyticsQuery, audienceLabel, calendarLabel, comparison, coverageLabel, drilldown, INITIAL_RANGE,
  numberLabel, previousDates,
} from "../lib/analytics";
import type { Metrics, Range, Recap, Report, RewardRow, Stream } from "../lib/analytics";
import { historyTime, sessionLabel } from "../lib/redemptionHistory";
import type { Filters, Reward, Session } from "../lib/redemptionHistory";
import CommunityPanel from "./Community";
import AudiencePanel from "./Audience";

type Props = { onHistory: (filters: Filters, snapshot: string) => void };
type Format = (iso: string) => string;

const card = { p: { xs: 1.75, sm: 2.75 }, minWidth: 0 };
const row = { display: "flex", flexWrap: "wrap", gap: 1, alignItems: "center" };
const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
const purple = "#9485ff";
const pink = "#ff7dd1";

const presets = [
  ["today", "Today"], ["7d", "7 days"], ["30d", "30 days"], ["90d", "90 days"],
  ["all", "All time"], ["custom", "Custom dates"], ["session", "Stream"],
] as const;

function useReport(range: Range, revision: number) {
  const { params, message } = analyticsQuery(range, browserZone);
  const url = params && "/api/analytics/summary?" + params;
  const [last, setLast] = useState<{ url: string; revision: number; report: Report }>();
  const [failure, setFailure] = useState<{ url: string; revision: number; text: string }>();

  useEffect(() => {
    if (!url) return;
    const request = new AbortController();
    const { signal } = request;
    setFailure(undefined);
    async function load(path: string) {
      try {
        const response = await apiFetch(path, { signal, cache: "no-store" });
        if (response.status === 401) throw new Error("Your session expired. Sign in again.");
        if (response.status === 422) throw new Error("Check your dates or select a different stream.");
        if (response.status === 429) throw new Error("Too many requests. Please try again in a minute.");
        if (!response.ok) throw new Error("Could not load analytics.");
        const report: Report = await response.json();
        if (!signal.aborted) setLast({ url: path, revision, report });
      } catch (error) {
        if (!signal.aborted) setFailure({ url: path, revision, text:
          error instanceof TypeError ? "Could not connect. Check your connection and retry."
          : error instanceof Error ? error.message : "Could not load analytics." });
      }
    }
    void load(url);
    return () => request.abort();
  }, [url, revision]);

  // Keep the session selector available during a request, but never show or export mismatched totals.
  const error = failure && failure.url === url && failure.revision === revision ? failure.text : null;
  const report = last && last.url === url && last.revision === revision && !error ? last.report : null;
  return { report, error, options: last?.report,
    message: range.period === "session" && last?.report.sessions.length === 0
      ? "No streams recorded yet. Choose a date range to see any unlinked redemptions." : message };
}

function exportReport(report: Report, selected: Session | null) {
  const csv = analyticsCsv(report, selected);
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "redemption-analytics-" + (selected ? "stream-" + selected.session_id :
    report.from_date ? report.from_date + "-to-" + report.to_date : "all-time") + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function FilterBar({ range, setRange, options, format }: {
  range: Range;
  setRange: (range: Range) => void;
  options?: Report;
  format: Format;
}) {
  return (
    <Stack spacing={1.5}>
      <Box role="group" aria-label="Analytics period" sx={row}>
        {presets.map(([period, label]) => (
          <Button key={period} variant={range.period === period ? "contained" : "outlined"}
            disabled={period === "session" && !options}
            aria-pressed={range.period === period} onClick={() => setRange({ ...range, period })}
            sx={filterButtonSx}>
            {label}
          </Button>
        ))}
      </Box>
      {range.period === "custom" && (
        <Box sx={{ ...row, "& input": { colorScheme: "dark", minWidth: 0 } }}>
          {(["from", "to"] as const).map(field => (
            <TextField key={field} size="small" type="date" label={field === "from" ? "From date" : "To date"}
              slotProps={{ inputLabel: { shrink: true } }} value={range[field]}
              sx={{ flex: "1 1 140px", maxWidth: 200 }}
              onChange={e => setRange({ ...range, [field]: e.target.value })} />
          ))}
        </Box>
      )}
      {range.period === "session" && (
        <Autocomplete size="small" sx={{ maxWidth: 560 }}
          value={options?.sessions.find(s => s.session_id === range.session?.session_id) ?? range.session}
          options={options?.sessions ?? []} noOptionsText="No recorded streams"
          getOptionKey={s => s.session_id}
          getOptionLabel={s => sessionLabel(s, format)}
          isOptionEqualToValue={(a, b) => a.session_id === b.session_id}
          onChange={(_, session) => setRange({ ...range, session })}
          renderInput={params => <TextField {...params} label="Stream" placeholder="Search by stream date" />}
        />
      )}
    </Stack>
  );
}

function Change({ value, previous }: { value: number; previous: number }) {
  return (
    <Box component="span" sx={{ color: value > previous ? "#94e8c5" : value < previous ? "#ffabc7" : "text.secondary", fontWeight: 600 }}>
      {comparison(value, previous)}
    </Box>
  );
}

function CompareStreams({ sessions, format, revision }: { sessions: Session[]; format: Format; revision: number }) {
  const compact = useMediaQuery("(max-width: 1050px)");
  const [ids, setIds] = useState<number[]>([]);
  const [retry, setRetry] = useState(0);
  const first = sessions.find(s => s.session_id === ids[0]) ?? sessions[0];
  const second = sessions.find(s => s.session_id === ids[1] && s !== first) ?? sessions.find(s => s !== first);
  const a = useReport({ ...INITIAL_RANGE, period: "session", session: second ? first : null }, revision + retry);
  const b = useReport({ ...INITIAL_RANGE, period: "session", session: second ?? null }, revision + retry);
  if (!second) return <Typography variant="body2">Record at least two streams to compare them.</Typography>;
  const values: [string, (report: Report) => string | number | null | undefined][] = [
    ["Redemptions", r => r.summary.total_events],
    ["Unique redeemers", r => r.summary.unique_viewers],
    ["First-time redeemers", r => r.community.first_time],
    ["Returning redeemers", r => r.community.returning],
    ["Check-in participants", r => r.community.checkins?.participants],
    ["Repeat check-ins", r => r.community.checkins?.repeat_participants],
    ["Beyond check-in", r => r.community.checkins?.also_redeemed],
    ["Coverage", r => coverageLabel(r.audience.coverage_pct)],
    ["Viewer-hours", r => r.audience.observed_seconds ? audienceLabel(r.audience.viewer_hours) : null],
    ["Average viewers", r => audienceLabel(r.audience.average_viewers)],
    ["Peak viewers", r => r.audience.peak_viewers],
    ["Observed redemptions", r => r.audience.observed_seconds ? r.audience.observed_events : null],
    ["Redemptions per 100 viewer-hours", r => audienceLabel(r.audience.events_per_100_viewer_hours)],
    ["Known points spent", r => r.spend.known_points],
    ["Unknown prices", r => r.spend.unknown_events],
  ];
  return (
    <Stack spacing={2}>
      <Typography variant="body2" color="text.secondary">
        Compare two full streams across all dates. The period above only applies to the main report.
      </Typography>
      <Stack direction={{ xs: "column", md: "row" }} spacing={1.5} sx={{ alignItems: "center" }}>
        {[first, second].map((chosen, i) => (
          <Autocomplete key={i} fullWidth disableClearable size="small" value={chosen}
            options={sessions} getOptionKey={s => s.session_id}
            getOptionLabel={s => compact ? format(s.started_at) : sessionLabel(s, format)}
            renderOption={({ key, ...props }, s) => <li key={key} {...props}>{sessionLabel(s, format)}</li>}
            sx={{ "& input": { fontSize: { xs: 14, sm: 15 } } }}
            getOptionDisabled={s => s === (i ? first : second)}
            onChange={(_, value) => setIds(i ? [first.session_id, value.session_id] : [value.session_id, second.session_id])}
            renderInput={params => <TextField {...params} label={i ? "Stream B" : "Stream A"}
              helperText={compact && (chosen.ended_at ? "Ended " + format(chosen.ended_at)
                : chosen.live ? "Live" : "End time unavailable")} />} />
        ))}
        <Button size="small" onClick={() => setIds([second.session_id, first.session_id])}>Swap</Button>
      </Stack>
      {a.error || b.error ? (
        <Alert severity="error" action={<Button onClick={() => setRetry(n => n + 1)}>Retry</Button>}>{a.error || b.error}</Alert>
      ) : !a.report || !b.report ? (
        <Typography role="status" variant="body2">Loading stream comparison…</Typography>
      ) : (
        <>
          <Table size="small" aria-label="Stream comparison"
            sx={{ tableLayout: "fixed", "& th, & td": { px: 0.75, py: 1, fontSize: 13, overflowWrap: "anywhere" } }}>
            <TableHead>
              <TableRow>
                <TableCell sx={{ width: "42%" }}>Metric</TableCell>
                <TableCell align="right" sx={{ color: "#b8afff" }}>Stream A</TableCell>
                <TableCell align="right" sx={{ color: "#ff9fdd" }}>Stream B</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {values.map(([label, read]) => (
                <TableRow key={label}>
                  <TableCell component="th" scope="row">{label}</TableCell>
                  {[read(a.report!), read(b.report!)].map((value, i) => (
                    <TableCell key={i} align="right">{typeof value === "number" ? numberLabel(value) : value ?? "—"}</TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Typography variant="body2" color="text.secondary">
            Rates use only redemptions during observed live intervals. A dash means the measure is unavailable.
          </Typography>
          {(!a.report.community.checkins || !b.report.community.checkins) && (
            <Typography variant="body2" color="text.secondary">Check-in metrics require a configured check-in reward.</Typography>
          )}
        </>
      )}
    </Stack>
  );
}

function Summary({ report, isSession }: { report: Report; isSession: boolean }) {
  const { summary, previous, from_date, to_date } = report;
  const average = (m: Metrics) => m.stream_count ? m.linked_events / m.stream_count : null;
  const stats = [
    ["Redemptions", summary.total_events, previous?.total_events],
    ["Unique redeemers", summary.unique_viewers, previous?.unique_viewers],
    ["Streams", summary.stream_count, previous?.stream_count],
    ["Redemptions / stream", average(summary), previous && average(previous)],
  ] as const;
  const dates = previous && from_date && to_date ? previousDates(from_date, to_date) : null;
  return (
    <Stack spacing={1.25}>
      <Typography variant="body2" color="text.secondary">
        {from_date && to_date ? (
          <>
            <strong>{calendarLabel(from_date)}{from_date !== to_date && " – " + calendarLabel(to_date)}</strong>
            {dates && " compared with " + calendarLabel(dates[0]) + (dates[0] !== dates[1] ? " – " + calendarLabel(dates[1]) : "")}
          </>
        ) : isSession ? "Selected stream" : "All recorded activity"}
      </Typography>
      <Box sx={{ display: "grid", gap: { xs: 1, sm: 1.75 }, gridTemplateColumns: { xs: "repeat(2, 1fr)", md: "repeat(4, 1fr)" } }}>
        {stats.map(([label, value, prior]) => (
          <Paper key={label} className="report-card" variant="outlined" sx={card}>
            <Typography variant="body2" color="text.secondary">{label}</Typography>
            <Typography sx={{ fontSize: { xs: 26, sm: 32 }, fontWeight: 700, letterSpacing: "-0.025em", overflowWrap: "anywhere" }}>
              {value === null ? "—" : numberLabel(value)}
            </Typography>
            {previous && (
              <Typography variant="body2" color="text.secondary">
                {prior != null && value != null
                  ? <><Change value={value} previous={prior} /> · previously {numberLabel(prior)}</>
                  : "No comparable average"}
              </Typography>
            )}
          </Paper>
        ))}
      </Box>
      {(summary.unlinked_events > 0 || summary.events_without_viewer_id > 0) && (
        <Typography variant="body2" color="text.secondary">
          {summary.unlinked_events > 0 && <>Totals and rewards include {numberLabel(summary.unlinked_events)} unlinked {summary.unlinked_events === 1 ? "event" : "events"}. Per-stream results only count linked events. </>}
          {summary.events_without_viewer_id > 0 && <>Events without a viewer ID ({numberLabel(summary.events_without_viewer_id)}) are excluded from unique counts.</>}
        </Typography>
      )}
    </Stack>
  );
}

function StreamChart({ streams, format, zone, open }: {
  streams: Stream[]; format: Format; zone: string; open: (stream: Stream) => void;
}) {
  const [active, setActive] = useState<number>();
  const current = streams.find(s => s.session_id === active) ?? streams[0];
  const short = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", timeZone: zone });
  const step = Math.max(1, Math.ceil(Math.max(...streams.map(s => s.total_events)) / 4));
  return (
    <>
      <Box sx={{ ...row, justifyContent: "space-between", my: 1.5 }}>
        <Typography variant="body2" sx={{ fontWeight: 600 }}>
          {format(current.started_at)}{current.live && " · Live"}
        </Typography>
        <Box sx={{ ...row, columnGap: 2 }}>
          <Typography variant="body2"><Box component="strong" sx={{ color: purple }}>● {numberLabel(current.total_events)}</Box> redemptions</Typography>
          <Typography variant="body2"><Box component="strong" sx={{ color: pink }}>● {numberLabel(current.unique_viewers)}</Box> unique redeemers</Typography>
        </Box>
      </Box>
      <Box role="group" aria-label="Redemptions and unique redeemers per stream"
        sx={{ position: "relative", height: 200, mt: 2.5, mb: 4.5, ml: 5 }}>
        {[0, 1, 2, 3, 4].map(i => (
          <Box key={i} aria-hidden sx={{ position: "absolute", bottom: i * 25 + "%", width: "100%", borderBottom: "1px dashed", borderColor: "divider" }}>
            <Typography variant="caption" color="text.secondary" sx={{ position: "absolute", right: "101%", transform: "translateY(-50%)" }}>
              {numberLabel(i * step)}
            </Typography>
          </Box>
        ))}
        <Box sx={{ display: "flex", justifyContent: "space-evenly", height: "100%" }}>
          {[...streams].reverse().map(s => (
            <ButtonBase key={s.session_id} onClick={() => open(s)}
              aria-label={`View full stream ${format(s.started_at)}, ${s.total_events} redemptions, ${s.unique_viewers} unique redeemers`}
              onPointerEnter={() => setActive(s.session_id)} onFocus={() => setActive(s.session_id)}
              sx={{ flex: 1, maxWidth: 130, minWidth: 0, gap: "4%", alignItems: "flex-end", justifyContent: "center",
                bgcolor: current === s ? "rgba(162,141,255,.09)" : "transparent", borderRadius: "6px 6px 0 0" }}>
              {([s.total_events, s.unique_viewers]).map((count, i) => (
                <Box key={i} sx={{ width: "28%", maxWidth: 30, bgcolor: i ? pink : purple, borderRadius: "4px 4px 0 0",
                  height: count / (step * 4) * 100 + "%", minHeight: count ? 2 : 0 }} />
              ))}
              <Typography variant="caption" color="text.secondary" sx={{ position: "absolute", top: "calc(100% + 6px)", fontSize: 11, lineHeight: 1.25 }}>
                {short.format(new Date(s.started_at))}
              </Typography>
            </ButtonBase>
          ))}
        </Box>
      </Box>
    </>
  );
}

function StreamBreakdown({ report, format, zone, open }: {
  report: Report; format: Format; zone: string; open: (stream: Stream) => void;
}) {
  const [view, setView] = useState<"chart" | "list">("chart");
  const [page, setPage] = useState(0);
  const desktop = useMediaQuery(theme.breakpoints.up("md"));
  const tablet = useMediaQuery(theme.breakpoints.up("sm"));
  const size = desktop ? 14 : tablet ? 9 : 5;
  const total = report.streams.length;
  const offset = Math.max(0, Math.min(page, Math.ceil(total / size) - 1)) * size;
  const streams = report.streams.slice(offset, offset + size);
  return (
    <Paper component="section" className="report-card" variant="outlined" sx={card}>
      <Box sx={{ ...row, justifyContent: "space-between" }}>
        <Typography variant="h6" component="h3">Activity by stream</Typography>
        <Box role="group" aria-label="Stream display" sx={row}>
          {(["chart", "list"] as const).map(mode => (
            <Button key={mode} size="small" aria-pressed={view === mode} onClick={() => setView(mode)}
              variant={view === mode ? "outlined" : "text"}>{mode === "chart" ? "Chart" : "List"}</Button>
          ))}
        </Box>
      </Box>
      {total === 0 ? <Typography variant="body2" color="text.secondary">No streams in this period.</Typography> : (
        <>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.75 }}>
            {report.from_date && "Only activity inside the selected dates counts, including parts of overlapping streams. "}
            Select a stream to open its full history.
          </Typography>
          {view === "chart" ? <StreamChart streams={streams} format={format} zone={zone} open={open} /> : (
            <Stack sx={{ mt: 1 }}>
              {streams.map(s => (
                <ButtonBase key={s.session_id} onClick={() => open(s)} aria-label={"View full stream " + format(s.started_at)}
                  sx={{ ...row, justifyContent: "space-between", borderBottom: "1px solid", borderColor: "divider",
                    py: 1.5, gap: 0.5, "&:hover": { bgcolor: "rgba(162,141,255,.08)" } }}>
                  <Typography component="span" variant="body2">{format(s.started_at)}{s.live && " · Live"}</Typography>
                  <Typography component="span" variant="body2" color="text.secondary">
                    {numberLabel(s.total_events)} redemptions · {numberLabel(s.unique_viewers)} unique redeemers
                  </Typography>
                </ButtonBase>
              ))}
            </Stack>
          )}
          {total > size && (
            <Box sx={{ ...row, justifyContent: "center", mt: 2 }}>
              <Button size="small" disabled={offset + size >= total} onClick={() => setPage(offset / size + 1)}>Older streams</Button>
              <Typography variant="caption" color="text.secondary">{offset + 1}–{offset + streams.length} of {total}</Typography>
              <Button size="small" disabled={!offset} onClick={() => setPage(offset / size - 1)}>Newer streams</Button>
            </Box>
          )}
        </>
      )}
    </Paper>
  );
}

function Rewards({ rewards, total, open }: { rewards: RewardRow[]; total: number; open: (reward: Reward) => void }) {
  const [expanded, setExpanded] = useState(false);
  const rows = expanded ? rewards : rewards.slice(0, 6);
  const titles = new Map<string, number>();
  for (const r of rewards) titles.set(r.reward_title, (titles.get(r.reward_title) ?? 0) + 1);
  return (
    <Paper component="section" className="report-card" variant="outlined" sx={card}>
      <Typography component="h3" variant="h6">Reward breakdown</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mt: 0.75, mb: 1 }}>
        {rewards.length ? "Select a reward to see who redeemed it. Repeat redeemers used it at least twice in this selection." : "No rewards redeemed in this period."}
      </Typography>
      {rows.map(r => {
        const share = total ? r.total_events / total * 100 : 0;
        return (
          <ButtonBase key={r.reward_id} onClick={() => open(r)}
            sx={{ display: "block", py: 1.25, width: "100%", textAlign: "left", "&:hover": { bgcolor: "rgba(162,141,255,.08)" } }}>
            <Box sx={{ ...row, justifyContent: "space-between", gap: 0.5 }}>
              <Typography component="span" sx={{ fontSize: 14, fontWeight: 600, overflowWrap: "anywhere" }}>{r.reward_title}</Typography>
              <Typography component="span" variant="body2" color="text.secondary">
                <strong>{numberLabel(r.total_events)}</strong> · {numberLabel(share)}% · {numberLabel(r.unique_viewers)} unique redeemers · {numberLabel(r.repeat_viewers)} repeat
              </Typography>
            </Box>
            {(titles.get(r.reward_title) ?? 0) > 1 && (
              <Typography component="span" variant="caption" color="text.secondary" sx={{ display: "block", overflowWrap: "anywhere" }}>
                ID {r.reward_id}
              </Typography>
            )}
            {r.previous_titles.length > 0 && (
              <Typography variant="caption" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>
                Previously {r.previous_titles.join(", ")}
              </Typography>
            )}
            <Box sx={{ mt: 1, height: 7, bgcolor: "rgba(255,255,255,.07)", borderRadius: 4 }}>
              <Box sx={{ width: share + "%", height: "100%", borderRadius: 4, background: "linear-gradient(90deg, #7c6bf1, #b197ff)" }} />
            </Box>
          </ButtonBase>
        );
      })}
      {rewards.length > 6 && <Button size="small" onClick={() => setExpanded(!expanded)}>
        {expanded ? "Show fewer rewards" : "Show all " + rewards.length + " rewards"}
      </Button>}
    </Paper>
  );
}

function StreamRecap({ recap, format, open }: { recap: Recap; format: Format; open: () => void }) {
  const { stream, sample_size, median_events, median_unique_viewers } = recap;
  return (
    <Paper component="section" className="report-card" variant="outlined" sx={card}>
      <Typography variant="h6" component="h3">Latest completed stream</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mt: 0.75 }}>
        {format(stream.started_at)} · Across all dates
      </Typography>
      <Stack spacing={1.5} sx={{ my: 2 }}>
        {([["Redemptions", stream.total_events, median_events], ["Unique redeemers", stream.unique_viewers, median_unique_viewers]] as const)
          .map(([label, value, previous]) => (
            <Box key={label}>
              <Box sx={{ ...row, justifyContent: "space-between" }}>
                <Typography variant="body2">{label}</Typography>
                <Typography sx={{ fontSize: 20, fontWeight: 700 }}>{numberLabel(value)}</Typography>
              </Box>
              {previous != null && (
                <Typography variant="body2" color="text.secondary">
                  <Change value={value} previous={previous} /> vs. median of {numberLabel(previous)}
                </Typography>
              )}
            </Box>
          ))}
      </Stack>
      <Typography variant="body2" color="text.secondary">
        {sample_size ? "Compared with the previous " + sample_size + " completed " + (sample_size === 1 ? "stream." : "streams.")
          : "No earlier completed streams to compare."}
      </Typography>
      <Button variant="outlined" onClick={open} sx={{ mt: 2 }}>View stream history</Button>
    </Paper>
  );
}

export default function Analytics({ onHistory }: Props) {
  const [range, setRange] = useState(INITIAL_RANGE);
  const [revision, setRevision] = useState(0);
  const { report, error, message, options } = useReport(range, revision);
  const { formatter, warning } = historyTime(options?.timezone ?? browserZone);
  const format = (iso: string) => formatter.format(new Date(iso));
  const selected = range.period === "session" ? report?.streams[0] ?? range.session : null;
  const refresh = () => setRevision(n => n + 1);
  const [beforeTimeline, setBeforeTimeline] = useState<Range>();
  const focusAudience = useRef(false);

  // A new range temporarily removes the report. Bring keyboard and scroll
  // focus back to the chart after a timeline drill-down or its return trip.
  useEffect(() => {
    if (!report || !focusAudience.current) return;
    focusAudience.current = false;
    const title = document.getElementById("audience-title");
    title?.focus({ preventScroll: true });
    title?.scrollIntoView({ block: "start" });
  }, [report]);

  function selectRange(next: Range) {
    focusAudience.current = false;
    setBeforeTimeline(undefined);
    setRange(next);
  }

  function openHistory(stream: Session | null, reward?: Reward) {
    if (report) onHistory(drilldown(report, stream, reward), report.snapshot);
  }

  return (
    <Stack component="section" aria-labelledby="analytics-title" spacing={2.25}
      sx={{ color: "text.primary", fontVariantNumeric: "tabular-nums" }}>
      <Box sx={{ ...row, justifyContent: "space-between" }}>
        <Box>
          <Typography id="analytics-title" component="h2" sx={{ fontWeight: 700, fontSize: 22 }}>Analytics</Typography>
          {options && (
            <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>
              {options.timezone_source === "channel" ? "Channel time" : options.timezone_source === "browser" ? "Browser time" : "Time zone"}
              {" · "}{options.timezone}{report && " · Updated " + format(report.snapshot)}
            </Typography>
          )}
        </Box>
        <Box sx={row}>
          <Button onClick={refresh} disabled={!report && !error}>Refresh</Button>
          <Button variant="outlined" disabled={!report} onClick={() => report && exportReport(report, selected)}>Export CSV</Button>
        </Box>
      </Box>
      {warning && <Alert severity="warning">{warning}</Alert>}
      <FilterBar range={range} setRange={selectRange} options={options} format={format} />
      {error ? (
        <Alert severity="error" action={<Button onClick={refresh}>Retry</Button>}>{error}</Alert>
      ) : message ? (
        <Typography variant="body2" role="status">{message}</Typography>
      ) : !report ? (
        <Box role="status">
          <Typography variant="body2" sx={{ mb: 1 }}>Loading analytics…</Typography>
          <LinearProgress />
        </Box>
      ) : <Summary report={report} isSession={range.period === "session"} />}
      {options && (
        <div hidden={!report}>
          <CommunityPanel report={options} allTime={range.period === "all"}>
            <CompareStreams sessions={options.sessions} format={format} revision={revision} />
          </CommunityPanel>
        </div>
      )}
      {report && (
        <>
          <AudiencePanel report={report} zone={formatter.resolvedOptions().timeZone}
            open={session => {
              focusAudience.current = true;
              setBeforeTimeline(range);
              setRange({ ...range, period: "session", session });
            }}
            back={beforeTimeline ? () => {
              focusAudience.current = true;
              setRange(beforeTimeline);
              setBeforeTimeline(undefined);
            } : undefined} />
          <StreamBreakdown report={report} zone={formatter.resolvedOptions().timeZone} format={format} open={openHistory} />
          <Box sx={{ display: "grid", gap: 2, alignItems: "start",
            gridTemplateColumns: { xs: "minmax(0, 1fr)", md: report.recap ? "minmax(0, 2fr) minmax(280px, 1fr)" : "minmax(0, 1fr)" } }}>
            <Rewards rewards={report.rewards} total={report.summary.total_events} open={reward => openHistory(selected, reward)} />
            {report.recap && (
              <StreamRecap recap={report.recap} format={format} open={() => openHistory(report.recap!.stream)} />
            )}
          </Box>
        </>
      )}
    </Stack>
  );
}
