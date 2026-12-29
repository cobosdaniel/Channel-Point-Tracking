import { useEffect, useRef, useState } from "react";
import {
  Alert, Autocomplete, Box, Button, Dialog, DialogActions, DialogContent,
  Stack, Tab, Table, TableBody, TableCell, TableHead, TableRow, Tabs, TextField,
  Typography, useMediaQuery,
} from "@mui/material";
import { createFilterOptions } from "@mui/material/Autocomplete";
import { filterButtonSx, theme } from "../theme";
import { apiFetch } from "../lib/apiFetch";
import { historyQuery, historyTime, NO_FILTERS, sessionLabel } from "../lib/redemptionHistory";
import type {
  Filters, HistoryOptions, HistoryPage, HistoryView, Reward, Viewer,
} from "../lib/redemptionHistory";

const path = "/api/redemptions/history";
const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

async function getHistory<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await apiFetch(url, { signal, cache: "no-store" });
  if (response.status === 401) throw new Error("Your session expired. Sign in again.");
  if (response.status === 429) throw new Error("Too many requests. Please try again in a minute.");
  if (!response.ok) throw new Error("Could not load redemption history.");
  return response.json();
}

// A slow response must never supply rows, suggestions or a copy action for newer filters.
function useHistoryData<T>(url: string | null, revision = 0, delay = 0): { data?: T; error?: string } {
  const [result, setResult] = useState<{ url: string; revision: number; data?: T; error?: string }>();
  useEffect(() => {
    setResult(undefined);
    if (!url) return;
    const request = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const data = await getHistory<T>(url, request.signal);
        if (!request.signal.aborted) setResult({ url, revision, data });
      } catch (error) {
        if (!request.signal.aborted) setResult({ url, revision,
          error: error instanceof TypeError ? "Could not connect to redemption history. Check your connection and retry."
            : error instanceof Error ? error.message : "Could not load redemption history." });
      }
    }, delay);
    return () => {
      clearTimeout(timer);
      request.abort();
    };
  }, [url, revision, delay]);
  return result && result.url === url && result.revision === revision ? result : {};
}

const periods = [
  ["all", "All time"], ["today", "Today"], ["live", "This stream"],
  ["past", "Past stream"], ["custom", "Custom dates"],
] as const;

const matchReward = createFilterOptions<Reward>({
  stringify: r => [r.reward_title, ...r.previous_titles, r.reward_id].join(" "),
});

function HistoryFilters({ filters, options, change, format }: {
  filters: Filters;
  options: HistoryOptions;
  change: (patch: Partial<Filters>) => void;
  format: (iso: string) => string;
}) {
  const { viewer, reward, period, from, to } = filters;
  const query = typeof viewer === "string" && viewer.trim();
  const suggestions = useHistoryData<Viewer[]>(query ? path + "/viewers?q=" + encodeURIComponent(query) : null, 0, 300);
  return (
    <Stack spacing={1.5}>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
        <Autocomplete<Viewer, false, false, true>
          freeSolo fullWidth size="small"
          value={typeof viewer === "string" ? null : viewer}
          inputValue={typeof viewer === "string" ? viewer : viewer.user_name}
          options={suggestions.data ?? []}
          loading={!!query && !suggestions.data && !suggestions.error}
          filterOptions={rows => rows}
          getOptionKey={v => typeof v === "string" ? v : v.user_id}
          getOptionLabel={v => typeof v === "string" ? v : v.user_name}
          isOptionEqualToValue={(option, value) => typeof value !== "string" && option.user_id === value.user_id}
          onInputChange={(_, value, reason) => {
            if (reason === "input" || reason === "clear") change({ viewer: value });
          }}
          onChange={(_, value) => change({ viewer: value ?? "" })}
          renderOption={({ key, ...props }, v) => (
            <li key={key} {...props}>{v.user_name} · ID {v.user_id}</li>
          )}
          renderInput={params => <TextField {...params} label="Viewer" placeholder="Search by name"
            slotProps={{ ...params.slotProps, htmlInput: { ...params.slotProps.htmlInput, maxLength: 255 } }}
            helperText={suggestions.error ? "Suggestions unavailable. You can still search by name."
              : typeof viewer === "string" ? "Choose a viewer to include all past names."
              : "Using all names for Twitch ID " + viewer.user_id} />}
        />
        <Autocomplete
          fullWidth size="small" value={reward} options={options.rewards}
          getOptionKey={r => r.reward_id}
          getOptionLabel={r => r.reward_title}
          filterOptions={matchReward}
          isOptionEqualToValue={(a, b) => a.reward_id === b.reward_id}
          onChange={(_, value) => change({ reward: value })}
          renderOption={({ key, ...props }, r) => (
            <li key={key} {...props}>
              <Box sx={{ overflowWrap: "anywhere" }}>
                {r.reward_title}
                <Typography variant="caption" component="div" color="text.secondary">
                  {r.previous_titles.length > 0 && "Previously " + r.previous_titles.join(", ") + " · "}
                  ID {r.reward_id}
                </Typography>
              </Box>
            </li>
          )}
          renderInput={params => <TextField {...params} label="Reward" placeholder="All rewards"
            helperText={reward ? "Reward ID " + reward.reward_id : "Includes renamed and retired rewards."} />}
        />
      </Stack>
      <Box role="group" aria-label="Time period" sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
        {periods.map(([value, label]) => (
          <Button key={value} sx={filterButtonSx} aria-pressed={period === value}
            variant={period === value ? "contained" : "outlined"}
            onClick={() => change({ period: value, past: value === "past" && !filters.past?.live ? filters.past : null })}>{label}</Button>
        ))}
        <Button size="small" sx={{ ml: "auto" }} onClick={() => change(NO_FILTERS)}>Clear filters</Button>
      </Box>
      {period === "custom" && (
        <Stack direction="row" spacing={1} sx={{ "& input": { colorScheme: "dark", minWidth: 0 } }}>
          <TextField type="date" size="small" label="From date" value={from}
            slotProps={{ inputLabel: { shrink: true } }}
            onChange={e => change({ from: e.target.value })} />
          <TextField type="date" size="small" label="To date" value={to}
            slotProps={{ inputLabel: { shrink: true } }}
            onChange={e => change({ to: e.target.value })} />
        </Stack>
      )}
      {period === "past" && (
        <Autocomplete
          size="small" value={filters.past} options={options.sessions.filter(s => !s.live)}
          getOptionKey={s => s.session_id}
          getOptionLabel={s => sessionLabel(s, format)}
          isOptionEqualToValue={(a, b) => a.session_id === b.session_id}
          onChange={(_, value) => change({ past: value })}
          renderInput={params => <TextField {...params} label="Stream" placeholder="Choose by stream date" />}
        />
      )}
    </Stack>
  );
}

function CopyNames({ url, count }: { url: string; count: number }) {
  const [copying, setCopying] = useState(false);
  const [message, setMessage] = useState("");
  const [manual, setManual] = useState("");
  const request = useRef<AbortController>();
  useEffect(() => () => request.current?.abort(), []);

  async function copy() {
    const controller = new AbortController();
    request.current = controller;
    setCopying(true);
    setMessage("");
    setManual("");
    try {
      const { rows } = await getHistory<{ rows: string[] }>(url, controller.signal);
      if (controller.signal.aborted) return;
      if (rows.length !== count) {
        setMessage("The viewer list changed. Refresh to copy it.");
        return;
      }
      const names = rows.join("\n");
      try {
        await navigator.clipboard.writeText(names);
        setMessage("Copied " + count.toLocaleString() + (count === 1 ? " name." : " names."));
      } catch {
        setManual(names);
      }
    } catch {
      setMessage("Could not load names. Try again.");
    } finally {
      setCopying(false);
    }
  }
  return (
    <>
      {message && <Typography role="status" variant="caption">{message}</Typography>}
      <Button size="small" variant="outlined" disabled={copying} onClick={copy}>
        {copying ? "Copying…" : "Copy names"}
      </Button>
      {manual && (
        <TextField fullWidth multiline maxRows={4} size="small" label="Clipboard unavailable. Copy these names manually."
          value={manual} slotProps={{ input: { readOnly: true } }} onFocus={e => e.target.select()} />
      )}
    </>
  );
}

function HistoryTable({ page, view, compact, format }: {
  page: HistoryPage;
  view: HistoryView;
  compact: boolean;
  format: (iso: string) => string;
}) {
  const viewers = view === "viewers";
  const headers = viewers ? ["Viewer", "Count", "Last redeemed"]
    : compact ? ["Time / Viewer", "Reward / Initial status"] : ["Time", "Viewer", "Reward", "Initial status"];
  return (
    <Table aria-label={viewers ? "Viewers" : "Redemptions"} size="small" stickyHeader
      sx={{ "& th": { bgcolor: "#281f44", color: "text.secondary" },
        "& th, & td": { px: { xs: 0.75, sm: 1.5 }, py: 1, fontSize: 13 },
        "& td": { overflowWrap: "anywhere" },
        "& tbody tr:nth-of-type(even)": { bgcolor: "rgba(255,255,255,0.025)" } }}>
      <TableHead>
        <TableRow>{headers.map(label => <TableCell key={label}>{label}</TableCell>)}</TableRow>
      </TableHead>
      <TableBody>
        {page.rows.map(row => "count" in row ? (
          <TableRow key={row.user_id}>
            <TableCell>{row.user_name}</TableCell>
            <TableCell>{row.count.toLocaleString()}</TableCell>
            <TableCell>{format(row.last_redeemed_at)}</TableCell>
          </TableRow>
        ) : (
          <TableRow key={row.event_id}>
            <TableCell>
              {format(row.redeemed_at)}
              {compact && <Box sx={{ fontWeight: 600 }}>{row.user_name}{!row.user_id && " (no ID)"}</Box>}
            </TableCell>
            {!compact && <TableCell>{row.user_name}{!row.user_id && " (no ID)"}</TableCell>}
            <TableCell>
              {row.reward_title}
              {compact && row.status && <Typography component="div" variant="caption" color="text.secondary">{row.status}</Typography>}
            </TableCell>
            {!compact && <TableCell>{row.status || "—"}</TableCell>}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

type HistoryProps = {
  liveSession?: number;
  close?: () => void;
  initialFilters?: Filters;
  initialSnapshot?: string;
  backToAnalytics?: () => void;
};

export function HistoryPanel({ liveSession, close, initialFilters = NO_FILTERS, initialSnapshot = "", backToAnalytics }: HistoryProps) {
  const compact = useMediaQuery(theme.breakpoints.down("sm"));
  const content = useRef<HTMLDivElement>(null);
  const [filters, setFilters] = useState(initialFilters);
  const [view, setView] = useState<HistoryView>("viewers");
  const [revision, setRevision] = useState(0);
  const [position, setPosition] = useState({ offset: 0, snapshot: initialSnapshot });

  const { data: recorded, error: optionsError } = useHistoryData<HistoryOptions>(
    path + "/options?browser_timezone=" + encodeURIComponent(browserZone), revision);
  // The dashboard keeps verifying Twitch while this panel is open. A saved
  // options response can predate that verification or the offline event.
  const options = recorded && {
    ...recorded,
    sessions: recorded.sessions.map((session, index) => ({
      ...session,
      live: index === 0 && !session.ended_at && session.session_id === liveSession,
    })),
  };
  const query = options && historyQuery(filters, options, browserZone);
  const params = query?.params;
  const search = new URLSearchParams(params);
  search.set("view", view);
  search.set("offset", String(position.offset));
  if (position.snapshot) search.set("snapshot", position.snapshot);
  const url = params ? path + "?" + search : null;
  const delay = typeof filters.viewer === "string" && filters.viewer && !position.snapshot ? 300 : 0;
  const { data: page, error: pageError } = useHistoryData<HistoryPage>(url, revision, delay);
  const error = optionsError || pageError;
  const zone = page ?? options;
  const { formatter, warning } = historyTime(zone?.timezone ?? browserZone);
  const format = (iso: string) => formatter.format(new Date(iso));
  const total = page && (view === "viewers" ? page.unique_viewers : page.total_events);
  useEffect(() => {
    // After a deletion or a change of day, the page we refreshed can be gone.
    if (page && page.offset > 0 && page.rows.length === 0) {
      setPosition({ offset: 0, snapshot: page.snapshot });
    }
  }, [page]);
  const copy = new URLSearchParams(params);
  copy.set("view", "names");
  if (page) copy.set("snapshot", page.snapshot);

  function change(patch: Partial<Filters>) {
    setFilters(previous => ({ ...previous, ...patch }));
    setPosition({ offset: 0, snapshot: "" });
  }

  function refresh() {
    setRevision(r => r + 1);
    setPosition(previous => ({ offset: previous.offset, snapshot: "" }));
  }

  // Keep the same history snapshot across pages and tabs even when the live feed receives events.
  function move(offset: number, tab = view) {
    setView(tab);
    setPosition({ offset, snapshot: page?.snapshot ?? position.snapshot });
    if (close && content.current) content.current.scrollTop = 0;
    if (!close) content.current?.scrollIntoView({ block: "start" });
  }

  const panel = (
      <>
        <Stack direction="row" sx={{ alignItems: "center", px: { xs: 1.5, sm: 3 }, py: 1.5 }}>
          <Box sx={{ flex: 1 }}>
            <Typography component="h2" id="history-title" sx={{ p: 0, fontSize: { xs: 18, sm: 22 }, fontWeight: 700 }}>
              Redemption history
            </Typography>
            {zone && (
              <Typography variant="caption" color="text.secondary">
                {zone.timezone_source === "channel" ? "Channel time" : zone.timezone_source === "browser" ? "Browser time" : "Time zone"} · {zone.timezone}
              </Typography>
            )}
          </Box>
          <Button size="small" onClick={refresh}>Refresh</Button>
          {close && <Button size="small" onClick={close}>Close</Button>}
        </Stack>
        <DialogContent dividers ref={content} sx={{ px: { xs: 1.5, sm: 3 }, py: 2.5, scrollMarginTop: 124 }}>
          {warning && <Alert severity="warning" sx={{ mb: 2 }}>{warning}</Alert>}
          {options && <HistoryFilters filters={filters} options={options} change={change} format={format} />}
          <Tabs value={view} aria-label="History view" onChange={(_, tab) => move(0, tab)} sx={{ mt: 1 }}>
            <Tab value="viewers" label="Viewers" />
            <Tab value="redemptions" label="Redemptions" />
          </Tabs>
          {error ? (
            <Alert severity="error" action={<Button onClick={refresh}>Retry</Button>}>{error}</Alert>
          ) : query?.message ? (
            <Typography role="status" sx={{ my: 2 }}>{query.message}</Typography>
          ) : !page ? (
            <Typography role="status" sx={{ my: 2 }}>Loading history…</Typography>
          ) : (
            <>
              <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap", my: 1.5 }}>
                <Typography role="status" variant="body2" sx={{ mr: "auto" }}>
                  <strong>{page.total_events.toLocaleString()}</strong> {page.total_events === 1 ? "redemption" : "redemptions"}
                  {" · "}<strong>{page.unique_viewers.toLocaleString()}</strong> unique {page.unique_viewers === 1 ? "viewer" : "viewers"}
                </Typography>
                {view === "viewers" && page.unique_viewers > 0 && (
                  <CopyNames key={copy.toString()} url={path + "?" + copy} count={page.unique_viewers} />
                )}
              </Box>
              {view === "viewers" && page.events_without_viewer_id > 0 && (
                <Typography color="text.secondary" variant="body2" sx={{ mb: 1.5 }}>
                  {page.events_without_viewer_id.toLocaleString()} {page.events_without_viewer_id === 1
                    ? "event has no Twitch viewer ID and appears"
                    : "events have no Twitch viewer ID and appear"} only in Redemptions.
                </Typography>
              )}
              {page.total_events === 0 ? (
                <Typography color="text.secondary" variant="body2">
                  {filters.viewer || filters.reward || filters.period !== "all"
                    ? "No redemptions match these filters." : "No redemptions have been recorded yet."}
                </Typography>
              ) : (
                <>
                  {view === "redemptions" && (
                    <Typography variant="caption" component="div" color="text.secondary" sx={{ mb: 1 }}>
                      Initial status was recorded at redemption. Fulfillment may have changed.
                    </Typography>
                  )}
                  {page.rows.length > 0 && <HistoryTable page={page} view={view} format={format} compact={compact} />}
                </>
              )}
            </>
          )}
        </DialogContent>
        {page && total !== undefined && total > page.limit && (
          <DialogActions sx={{ justifyContent: "center" }}>
            <Button disabled={page.offset === 0} onClick={() => move(page.offset - page.limit)}>Previous</Button>
            <Typography variant="body2">
              {(page.offset + 1).toLocaleString()}–{(page.offset + page.rows.length).toLocaleString()} of {total.toLocaleString()}
            </Typography>
            <Button disabled={page.offset + page.limit >= total} onClick={() => move(page.offset + page.limit)}>Next</Button>
          </DialogActions>
        )}
      </>
  );
  const surface = {
    "& .MuiFormHelperText-root": { mx: 0, overflowWrap: "anywhere" } };
  return (
    <>
      {close ? (
        <Dialog open fullWidth fullScreen={compact} maxWidth="md" aria-labelledby="history-title" onClose={close}
          slotProps={{ paper: { sx: { ...surface, height: "100%" } } }}>
          {panel}
        </Dialog>
      ) : (
        <>
          {backToAnalytics && <Button onClick={backToAnalytics} sx={{ mb: 1 }}>← Back to Analytics</Button>}
          <Box component="section" className="report-card" aria-labelledby="history-title"
            sx={{ ...surface, overflow: "hidden" }}>
            {panel}
          </Box>
        </>
      )}
    </>
  );
}

export default function RedemptionHistory({ liveSession }: { liveSession?: number }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="outlined" size="small" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        View history
      </Button>
      {open && <HistoryPanel liveSession={liveSession} close={() => setOpen(false)} />}
    </>
  );
}
