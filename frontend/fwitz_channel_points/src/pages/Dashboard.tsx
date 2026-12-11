import { useEffect, useState, useRef } from "react";
import QuickDateFilter from "../components/QuickDateFilter";
import StreamCorrections from "../components/StreamCorrections";
import StreakRecovery from "../components/StreakRecovery";
import StreakRules from "../components/StreakRules";
import { ALL_TIME } from "../lib/dateFilter";
import type { DateFilterState } from "../lib/dateFilter";
import { apiFetch } from "../lib/apiFetch";
import Autocomplete from "@mui/material/Autocomplete";
import TextField from "@mui/material/TextField";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import Paper from "@mui/material/Paper";
import Divider from "@mui/material/Divider";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemText from "@mui/material/ListItemText";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import Alert from "@mui/material/Alert";
import Tabs from "@mui/material/Tabs";
import Tab from "@mui/material/Tab";
import Switch from "@mui/material/Switch";
import FormControlLabel from "@mui/material/FormControlLabel";

const API_BASE = import.meta.env.VITE_API_URL;

const MAX_STORED = 50;
const VISIBLE_COUNT = 10;
const STREAM_PAGE_SIZE = 20;

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const medalColors: Record<number, string> = { 1: "#FFD700", 2: "#C0C0C0", 3: "#CD7F32" };
const medalLabel:  Record<number, string> = { 1: "1st",     2: "2nd",     3: "3rd"     };

type Redemption = {
  user_name:    string;
  reward_title: string;
  redeemed_at:  string;
  status:       string;
};

type Reward = {
  id: string;
  title: string;
  cost?: number;
  is_enabled?: boolean;
};

type LeaderboardEntry = {
  user_name: string;
  count:     number;
};

type PointsEntry = {
  user_name: string;
  total_points:  number;
  count_1st:     number;
  count_2nd:     number;
  count_3rd:     number;
  count_lurker:  number;
  count_checkin: number;
};

type PointConfig = {
  reward_1st:    string | null;
  reward_2nd:    string | null;
  reward_3rd:    string | null;
  reward_lurker: string | null;
  checkin:       string | null;
};

type StreakEntry = {
  user_name:      string;
  streak:         number;
  longest_streak: number;
  updated_at:     string | null;
};

type StreamRedemptionPoint = {
  session_id:       number;
  started_at:       string;
  ended_at:         string | null;
  redemption_count: number;
};

type RewardPopularity = {
  id:               string;
  title:            string;
  cost:             number | null;
  is_enabled:       boolean | null;
  redemption_count: number;
};

type ScheduleDay = {
  day:   string;
  start: string;
  end:   string;
};

type StreamStatus = {
  live:           boolean;
  session_id?:    number;
  started_at?:    string;
  required_day?:  boolean;
  scheduled_day?: string | null;
};

// Shared card styles matching CRUD template structure with our color scheme
const cardSx = {
  background: "rgba(21, 18, 40, 0.95)",
  border: "1px solid rgba(255,255,255,0.07)",
  borderRadius: "12px",
  overflow: "hidden",
};

const cardHeaderSx = {
  px: 2.5,
  py: 1.75,
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  minHeight: 56,
  flexWrap: "wrap" as const,
  gap: 1.5,
};

function SectionCard({
  title,
  action,
  children,
  sx = {},
}: {
  title: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  sx?: object;
}) {
  return (
    <Paper elevation={0} sx={{ ...cardSx, ...sx }}>
      <Box sx={cardHeaderSx}>
        <Typography variant="h6" sx={{ fontWeight: 600, color: "#f4ecff", fontSize: "15px" }}>
          {title}
        </Typography>
        {action && <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap", minWidth: 0 }}>{action}</Box>}
      </Box>
      <Divider sx={{ borderColor: "rgba(255,255,255,0.07)" }} />
      <Box sx={{ p: 2.5 }}>{children}</Box>
    </Paper>
  );
}

function RewardDropdown({
  value,
  options,
  onChange,
}: {
  value: string;
  options: Reward[];
  onChange: (v: string) => void;
}) {
  const selectedReward = options.find((r) => r.id === value) ?? null;

  return (
    <Autocomplete
      size="small"
      options={options}
      value={selectedReward}
      onChange={(_: React.SyntheticEvent, newValue: Reward | null) =>
        onChange(newValue?.id ?? "")
      }
      getOptionLabel={(option: Reward) => option.title}
      isOptionEqualToValue={(option: Reward, value: Reward) => option.id === value.id}
      sx={{
        width: 240,
        "& .MuiInputBase-root": {
          color: "#f4ecff",
          background: "rgba(255,255,255,0.06)",
          fontSize: "12px",
        },
        "& .MuiOutlinedInput-notchedOutline": {
          borderColor: "rgba(255,255,255,0.12)",
        },
        "& .MuiSvgIcon-root": {
          color: "#c5bcff",
        },
      }}
      renderInput={(params) => (
        <TextField
          {...params}
          placeholder="Search rewards"
          slotProps={{
            ...params.slotProps,
            htmlInput: { ...params.slotProps?.htmlInput, "aria-label": "Search rewards" },
          }}
        />
      )}
    />
  );
}

function EmptyState({ message }: { message: string }) {
  return (
    <Typography sx={{ color: "#a090c0", fontSize: "13px", py: 1 }}>{message}</Typography>
  );
}

function formatStreamDate(iso: string) {
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function formatFullStreamDate(iso: string) {
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function exportStreamsCsv(data: StreamRedemptionPoint[]) {
  const header = "Stream Date,Redemptions\n";
  const body = data.map((d) => `${formatFullStreamDate(d.started_at)},${d.redemption_count}`).join("\n");
  const blob = new Blob([header + body], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "redemptions-per-stream.csv";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

// Path for a bar with rounded top corners, square at the baseline.
function topRoundedBarPath(x: number, y: number, w: number, h: number, r: number) {
  if (h <= 0) return "";
  const radius = Math.max(0, Math.min(r, w / 2, h));
  return `M ${x} ${y + h}
          L ${x} ${y + radius}
          Q ${x} ${y} ${x + radius} ${y}
          L ${x + w - radius} ${y}
          Q ${x + w} ${y} ${x + w} ${y + radius}
          L ${x + w} ${y + h}
          Z`;
}

function RedemptionsPerStreamChart({ data }: { data: StreamRedemptionPoint[] }) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const width  = 720;
  const height = 220;
  const padding = { top: 16, right: 12, bottom: 28, left: 34 };
  const chartW = width  - padding.left - padding.right;
  const chartH = height - padding.top  - padding.bottom;

  const maxCount = Math.max(1, ...data.map((d) => d.redemption_count));
  const niceMax  = Math.max(5, Math.ceil(maxCount / 5) * 5);
  const yTicks   = [0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(niceMax * f));

  const barSlot  = chartW / data.length;
  const barWidth = Math.min(24, barSlot * 0.6);
  // Thin out x-axis labels once there are too many bars to label every one legibly.
  const labelEvery = Math.max(1, Math.ceil(data.length / 7));

  const xFor = (i: number) => padding.left + barSlot * i + (barSlot - barWidth) / 2;
  const yFor = (count: number) => padding.top + chartH - (count / niceMax) * chartH;

  const hovered = hoverIdx !== null ? data[hoverIdx] : null;
  const tooltipLeftPct = hoverIdx !== null
    ? ((padding.left + barSlot * (hoverIdx + 0.5)) / width) * 100
    : 0;

  return (
    <Box sx={{ position: "relative" }}>
      <Box
        component="svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="Channel point redemptions per stream"
        sx={{ width: "100%", height: "auto", display: "block", overflow: "visible" }}
      >
        {yTicks.map((tick, i) => {
          const y = yFor(tick);
          return (
            <g key={i}>
              <line
                x1={padding.left} x2={width - padding.right} y1={y} y2={y}
                stroke="rgba(255,255,255,0.1)" strokeWidth={1} strokeDasharray="4 4"
              />
              <text x={padding.left - 8} y={y + 3} textAnchor="end" fontSize={10} fill="#6a5c80">
                {tick}
              </text>
            </g>
          );
        })}

        {data.map((d, i) => {
          const barH   = (d.redemption_count / niceMax) * chartH;
          const x      = xFor(i);
          const y      = padding.top + chartH - barH;
          const active = hoverIdx === i;
          return (
            <g key={d.session_id}>
              <path d={topRoundedBarPath(x, y, barWidth, barH, 4)} fill={active ? "#a396ff" : "#8b7bff"} />
              {i % labelEvery === 0 && (
                <text
                  x={x + barWidth / 2}
                  y={height - padding.bottom + 16}
                  textAnchor="middle"
                  fontSize={10}
                  fill="#6a5c80"
                >
                  {formatStreamDate(d.started_at)}
                </text>
              )}
              {/* Hit target spans the full bar slot, not just the painted bar. */}
              <rect
                x={padding.left + barSlot * i}
                y={padding.top}
                width={barSlot}
                height={chartH}
                fill="transparent"
                tabIndex={0}
                role="button"
                aria-label={`${formatStreamDate(d.started_at)}: ${d.redemption_count} redemption${d.redemption_count === 1 ? "" : "s"}`}
                onPointerEnter={() => setHoverIdx(i)}
                onPointerLeave={() => setHoverIdx((cur) => (cur === i ? null : cur))}
                onFocus={() => setHoverIdx(i)}
                onBlur={() => setHoverIdx((cur) => (cur === i ? null : cur))}
              />
            </g>
          );
        })}
      </Box>

      {hovered && (
        <Box
          sx={{
            position: "absolute",
            top: 4,
            left: `${tooltipLeftPct}%`,
            transform: "translateX(-50%)",
            background: "#1a1330",
            border: "1px solid rgba(255,255,255,0.12)",
            borderRadius: "8px",
            px: 1.25,
            py: 0.75,
            pointerEvents: "none",
            whiteSpace: "nowrap",
            zIndex: 1,
          }}
        >
          <Typography sx={{ fontSize: "13px", fontWeight: 700, color: "#f4ecff" }}>
            {hovered.redemption_count} redemption{hovered.redemption_count === 1 ? "" : "s"}
          </Typography>
          <Typography sx={{ fontSize: "11px", color: "#a090c0" }}>
            {formatStreamDate(hovered.started_at)}
          </Typography>
        </Box>
      )}

      <Stack direction="row" spacing={1} sx={{ alignItems: "center", justifyContent: "center", mt: 1 }}>
        <Box sx={{ width: 10, height: 10, borderRadius: "2px", background: "#8b7bff", flexShrink: 0 }} />
        <Typography sx={{ fontSize: "12px", color: "#a090c0" }}>Redemptions</Typography>
      </Stack>
    </Box>
  );
}

function RedemptionsPerStreamList({ data }: { data: StreamRedemptionPoint[] }) {
  return (
    <List disablePadding>
      {[...data].reverse().map((d) => (
        <ListItem key={d.session_id} disableGutters sx={{ px: 1, py: 0.75, borderRadius: "8px" }}>
          <ListItemText
            primary={new Date(d.started_at).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}
            slotProps={{ primary: { sx: { fontSize: "13px", color: "#cbbce4" } } }}
          />
          <Typography sx={{ fontSize: "14px", fontWeight: 700, color: "#8b7bff" }}>
            {d.redemption_count}
          </Typography>
        </ListItem>
      ))}
    </List>
  );
}

function StreamDateRangeHeader({
  data, offset, total, loading, onOlder, onNewer,
}: {
  data: StreamRedemptionPoint[]; offset: number; total: number; loading: boolean;
  onOlder: () => void; onNewer: () => void;
}) {
  const hasOlder = offset + STREAM_PAGE_SIZE < total;
  const hasNewer = offset > 0;
  const rangeLabel = data.length > 0
    ? `${formatFullStreamDate(data[0].started_at)} – ${formatFullStreamDate(data[data.length - 1].started_at)}`
    : "No streams yet";

  const navBtnSx = {
    minWidth: 0, width: 28, height: 28, borderRadius: "8px",
    color: "#c5bcff", fontSize: "16px",
    "&:hover": { background: "rgba(139,123,255,0.12)" },
    "&.Mui-disabled": { color: "#3d3554" },
  };

  return (
    <Box sx={{
      display: "flex", alignItems: "center", justifyContent: "space-between",
      mb: 2, pb: 1.5, borderBottom: "1px solid rgba(255,255,255,0.07)",
    }}>
      <Button disabled={!hasOlder || loading} onClick={onOlder} sx={navBtnSx} aria-label="Older streams">
        ‹
      </Button>
      <Box sx={{ textAlign: "center" }}>
        <Typography sx={{ fontSize: "13px", fontWeight: 700, color: "#c5bcff" }}>
          {rangeLabel}
        </Typography>
        <Typography sx={{ fontSize: "11px", color: "#6a5c80" }}>
          {data.length} stream{data.length === 1 ? "" : "s"}
        </Typography>
      </Box>
      <Button disabled={!hasNewer || loading} onClick={onNewer} sx={navBtnSx} aria-label="More recent streams">
        ›
      </Button>
    </Box>
  );
}

function RedemptionsPerStreamCard({
  data, loading, offset, total, onOlder, onNewer,
  filter, onFilterChange,
}: {
  data: StreamRedemptionPoint[]; loading: boolean; offset: number; total: number;
  onOlder: () => void; onNewer: () => void;
  filter: DateFilterState;
  onFilterChange: (value: DateFilterState) => void;
}) {
  const [view, setView] = useState<"chart" | "list">("chart");

  const toggleBtnSx = (on: boolean) => ({
    fontSize: "11px", fontWeight: 600, minWidth: 0, px: 1, py: 0.25,
    textTransform: "none" as const,
    color: on ? "#c5bcff" : "#6a5c80",
    background: on ? "rgba(139,123,255,0.15)" : "transparent",
    "&:hover": { background: on ? "rgba(139,123,255,0.22)" : "rgba(255,255,255,0.05)" },
  });

  return (
    <SectionCard
      title="Redemptions per Stream"
      action={
        <Stack direction="row" useFlexGap spacing={1.5} sx={{ alignItems: "center", flexWrap: "wrap" }}>
          <QuickDateFilter value={filter} onChange={onFilterChange} />
          {data.length > 0 && (
            <Stack direction="row" spacing={0.5}>
              <Button size="small" onClick={() => setView("chart")} sx={toggleBtnSx(view === "chart")}>
                Chart
              </Button>
              <Button size="small" onClick={() => setView("list")} sx={toggleBtnSx(view === "list")}>
                List
              </Button>
            </Stack>
          )}
        </Stack>
      }
    >
      <Typography sx={{ fontSize: "12px", color: "#6a5c80", mb: 1.5 }}>
        Redemptions used each stream. Viewer-count correlation is coming soon.
      </Typography>
      {data.length === 0 && loading ? (
        <Box sx={{ display: "flex", justifyContent: "center", py: 2 }}>
          <CircularProgress size={24} sx={{ color: "#8b7bff" }} />
        </Box>
      ) : data.length === 0 ? (
        <EmptyState message="No stream data yet." />
      ) : (
        <>
          <Box sx={{ opacity: loading ? 0.5 : 1, transition: "opacity 0.15s", pointerEvents: loading ? "none" : "auto" }}>
            <StreamDateRangeHeader data={data} offset={offset} total={total} loading={loading} onOlder={onOlder} onNewer={onNewer} />
            {view === "chart" ? <RedemptionsPerStreamChart data={data} /> : <RedemptionsPerStreamList data={data} />}
          </Box>
          <Box sx={{ textAlign: "center", mt: 2, pt: 1.5, borderTop: "1px solid rgba(255,255,255,0.07)" }}>
            <Button
              size="small"
              onClick={() => exportStreamsCsv(data)}
              sx={{ fontSize: "12px", fontWeight: 600, color: "#8b7bff", textTransform: "none" }}
            >
              Export Data
            </Button>
          </Box>
        </>
      )}
    </SectionCard>
  );
}

function RewardPopularityBars({ data }: { data: RewardPopularity[] }) {
  const maxCount = Math.max(1, ...data.map((r) => r.redemption_count));

  return (
    <Stack spacing={1.25}>
      {data.map((r) => {
        const pct = r.redemption_count > 0 ? Math.max((r.redemption_count / maxCount) * 100, 2) : 0;
        return (
          <Box key={r.id} sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
            <Box sx={{ width: 168, flexShrink: 0, overflow: "hidden" }}>
              <Typography
                title={r.title}
                sx={{
                  fontSize: "13px", fontWeight: 600, color: "#f4ecff",
                  overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
                }}
              >
                {r.title}
              </Typography>
              <Stack direction="row" spacing={0.75} sx={{ alignItems: "center" }}>
                {r.cost != null && (
                  <Typography sx={{ fontSize: "11px", color: "#6a5c80" }}>{r.cost} pts</Typography>
                )}
                {r.is_enabled === false && (
                  <Typography sx={{
                    fontSize: "10px", fontWeight: 700, color: "#a090c0", letterSpacing: "0.02em",
                    background: "rgba(255,255,255,0.06)", borderRadius: "4px", px: 0.5, py: "1px",
                  }}>
                    DISABLED
                  </Typography>
                )}
              </Stack>
            </Box>
            <Box
              sx={{
                flex: 1, position: "relative", height: 18,
                background: "rgba(255,255,255,0.04)", borderRadius: "4px",
              }}
            >
              <Box
                sx={{
                  position: "absolute", left: 0, top: 0, bottom: 0,
                  width: `${pct}%`,
                  background: "#8b7bff",
                  borderRadius: "0 4px 4px 0",
                }}
              />
            </Box>
            <Typography
              sx={{
                width: 30, textAlign: "right", flexShrink: 0,
                fontSize: "13px", fontWeight: 700, color: "#c5bcff",
                fontVariantNumeric: "tabular-nums",
              }}
            >
              {r.redemption_count}
            </Typography>
          </Box>
        );
      })}
    </Stack>
  );
}

function RewardPopularityCard({
  data, loading, filter, onFilterChange,
}: {
  data: RewardPopularity[]; loading: boolean;
  filter: DateFilterState;
  onFilterChange: (value: DateFilterState) => void;
}) {
  return (
    <SectionCard
      title="Reward Popularity"
      action={<QuickDateFilter value={filter} onChange={onFilterChange} />}
    >
      <Typography sx={{ fontSize: "12px", color: "#6a5c80", mb: 1.5 }}>
        Ranked by redemptions — most common at the top, least likely at the bottom.
        Suggestions (e.g. lowering the price on slow rewards) are coming soon.
      </Typography>
      {loading ? (
        <Box sx={{ display: "flex", justifyContent: "center", py: 2 }}>
          <CircularProgress size={24} sx={{ color: "#8b7bff" }} />
        </Box>
      ) : data.length === 0 ? (
        <EmptyState message="No rewards configured yet." />
      ) : (
        <Box sx={{ overflowY: "auto", maxHeight: `${8 * 40}px`, pr: 0.5 }}>
          <RewardPopularityBars data={data} />
        </Box>
      )}
    </SectionCard>
  );
}

type DashboardTab = "overview" | "analytics";

export default function Dashboard() {
  const wsRef = useRef<WebSocket | null>(null);

  const [activeTab, setActiveTab] = useState<DashboardTab>("overview");

  const [dashboardData, setDashboardData] = useState({
    login: "", broadcaster_id: "", client_id: "", scopes: [] as string[],
  });
  const [loading, setLoading] = useState(true);
  const [error,   setError]   = useState("");

  const [trackingEnabled, setTrackingEnabled] = useState(true);
  const [trackingSaving,  setTrackingSaving]  = useState(false);
  const [trackingError,   setTrackingError]   = useState("");

  // Shown once right after signing in (flag set by App.tsx on the login handoff).
  const [trackingNoticeOpen, setTrackingNoticeOpen] = useState(() => {
    try {
      if (sessionStorage.getItem("show_tracking_notice")) {
        sessionStorage.removeItem("show_tracking_notice");
        return true;
      }
    } catch {
      // sessionStorage unavailable — the top-of-page banner still covers it
    }
    return false;
  });

  async function toggleTracking(enabled: boolean) {
    setTrackingSaving(true);
    setTrackingError("");
    try {
      const res = await apiFetch("/api/tracking", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      });
      if (!res.ok) throw new Error();
      const data = await res.json();
      setTrackingEnabled(data.tracking_enabled);
    } catch {
      setTrackingError("Couldn't update tracking. Try again.");
    } finally {
      setTrackingSaving(false);
    }
  }

  const [redemptions,  setRedemptions]  = useState<Redemption[]>([]);
  const [rewards, setRewards] = useState<Reward[]>([]);
  const [streamStatus, setStreamStatus] = useState<StreamStatus>({ live: false });

  const [lbReward,    setLbReward]    = useState("");
  const [leaderboard, setLeaderboard] = useState<LeaderboardEntry[]>([]);
  const [lbLoading,   setLbLoading]   = useState(false);
  const [lbFilter, setLbFilter] = useState<DateFilterState>(ALL_TIME);

  const [streakReward,  setStreakReward]  = useState("");
  const [streaks,       setStreaks]       = useState<StreakEntry[]>([]);
  const [streakLoading, setStreakLoading] = useState(false);
  const [streakRevision, setStreakRevision] = useState(0);
  const [redemptionRevision, setRedemptionRevision] = useState(0);
  const streakRequestVersion = useRef(0);

  const [pendingStreakReward,   setPendingStreakReward]   = useState<string | null>(null);
  const [confirmDialogOpen,     setConfirmDialogOpen]     = useState(false);
  const [streakRewardSaving,    setStreakRewardSaving]    = useState(false);

  const [pointsEntries,   setPointsEntries]   = useState<PointsEntry[]>([]);
  const [pointsLoading,   setPointsLoading]   = useState(false);
  const [pointsFilter, setPointsFilter] = useState<DateFilterState>(ALL_TIME);
  const [pointConfig,     setPointConfig]     = useState<PointConfig>({ reward_1st: null, reward_2nd: null, reward_3rd: null, reward_lurker: null, checkin: null });
  const [pointConfigOpen, setPointConfigOpen] = useState(false);
  const [pendingConfig,   setPendingConfig]   = useState<PointConfig>({ reward_1st: null, reward_2nd: null, reward_3rd: null, reward_lurker: null, checkin: null });
  const [pointConfigSaving, setPointConfigSaving] = useState(false);

  const [schedule,        setSchedule]        = useState<ScheduleDay[]>(DAYS.map((d) => ({ day: d, start: "", end: "" })));
  const [selectedDays,    setSelectedDays]     = useState<Set<string>>(new Set());
  const [scheduleTz,      setScheduleTz]       = useState<string>(() => {
    try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; }
    catch { return "UTC"; }
  });
  // Days the streamer has put into "window" mode (vs the all-day default).
  const [windowDays,      setWindowDays]        = useState<Set<string>>(new Set());
  const [scheduleLoading, setScheduleLoading]  = useState(false);
  const [scheduleSaved,   setScheduleSaved]    = useState(false);
  const [scheduleSupported, setScheduleSupported] = useState(true);

  const [streamRedemptions,        setStreamRedemptions]        = useState<StreamRedemptionPoint[]>([]);
  const [streamRedemptionsLoading, setStreamRedemptionsLoading] = useState(false);
  const [streamOffset,             setStreamOffset]             = useState(0);
  const [streamTotal,              setStreamTotal]              = useState(0);
  const [streamFilter, setStreamFilter] = useState<DateFilterState>(ALL_TIME);

  const [rewardPopularity,        setRewardPopularity]        = useState<RewardPopularity[]>([]);
  const [rewardPopularityLoading, setRewardPopularityLoading] = useState(false);
  const [rewardPopularityFilter, setRewardPopularityFilter] = useState<DateFilterState>(ALL_TIME);

  // ── Initial fetch ───────────────────────────────────────────────────────────
  useEffect(() => {
    async function init() {
      try {
        const [dashRes, redRes, rewardsRes] = await Promise.all([
          apiFetch("/api/dashboard"),
          apiFetch("/api/redemptions"),
          apiFetch("/api/rewards"),
        ]);

        if (!dashRes.ok) {
          throw new Error(dashRes.status === 401 ? "You are not logged in." : "Failed to load dashboard.");
        }

        const dashData           = await dashRes.json();
        const redData: Redemption[] = redRes.ok ? await redRes.json() : [];

        setDashboardData(dashData);
        setTrackingEnabled(dashData.tracking_enabled ?? true);
        setRedemptions(redData.slice(0, MAX_STORED));

        const rewardData: Reward[] = rewardsRes.ok ? await rewardsRes.json() : [];
        setRewards(rewardData);

        if (rewardData.length > 0) {
          setLbReward(rewardData[0].id);
        }

        const [pcRes, srRes, schedRes] = await Promise.allSettled([
          apiFetch("/api/point-config"),
          apiFetch("/api/streak-reward"),
          apiFetch("/api/streak-schedule"),
        ]);

        if (pcRes.status === "fulfilled" && pcRes.value.ok) {
          const pc = await pcRes.value.json();
          setPointConfig(pc);
          setPendingConfig(pc);
        }

        if (srRes.status === "fulfilled" && srRes.value.ok) {
          const srData = await srRes.value.json();
          const configured = srData.reward_id;
          const match = rewardData.find((r) => r.id === configured);
          setStreakReward(match ? configured : (rewardData[0]?.id ?? ""));
        } else {
          setStreakReward(rewardData[0]?.id ?? "");
        }

        if (schedRes.status === "fulfilled" && schedRes.value.ok) {
          const schedData = await schedRes.value.json();
          const saved: Record<string, { start: string; end: string }> = {};
          for (const s of schedData.scheduled_days ?? []) {
            // Accept the new {start,end} shape, falling back to legacy {time}.
            saved[s.day] = { start: s.start ?? s.time ?? "", end: s.end ?? "" };
          }
          setSchedule(DAYS.map((d) => ({ day: d, start: saved[d]?.start ?? "", end: saved[d]?.end ?? "" })));
          setSelectedDays(new Set(Object.keys(saved)));
          setWindowDays(new Set(Object.keys(saved).filter((d) => saved[d].start && saved[d].end)));
          if (schedData.timezone) setScheduleTz(schedData.timezone);
        } else {
          setScheduleSupported(false);
        }

      } catch (err) {
        setError(err instanceof Error && err.message ? err.message : "Something went wrong.");
      } finally {
        setLoading(false);
      }
    }
    init();
  }, []);

  // ── Leaderboard fetch ───────────────────────────────────────────────────────
  useEffect(() => {
    if (!lbReward) return;
    let cancelled = false;
    setLbLoading(true);
    const params = new URLSearchParams({ reward_id: lbReward });
    if (lbFilter.from) params.set("from_date", lbFilter.from);
    if (lbFilter.to)   params.set("to_date",   lbFilter.to);
    apiFetch(`/api/leaderboard?${params}`)
      .then((r) => r.json()).then((data) => { if (!cancelled) setLeaderboard(data); }).catch(console.error).finally(() => { if (!cancelled) setLbLoading(false); });
    return () => { cancelled = true; };
  }, [lbReward, lbFilter.from, lbFilter.to, redemptionRevision]);

  // ── Streaks fetch ───────────────────────────────────────────────────────────
  useEffect(() => {
    if (loading || !dashboardData.login) return;
    let cancelled = false;
    const version = ++streakRequestVersion.current;
    setStreakLoading(true);
    Promise.all([
      apiFetch("/api/streaks").then((r) => r.ok ? r.json() : []),
      apiFetch(`/api/public/${encodeURIComponent(dashboardData.login)}/status`).then((r) => r.ok ? r.json() : null),
    ])
      .then(([data, status]) => {
        if (!cancelled && version === streakRequestVersion.current) {
          setStreaks(data);
          if (status) setStreamStatus(status);
        }
      })
      .catch(console.error)
      .finally(() => { if (!cancelled && version === streakRequestVersion.current) setStreakLoading(false); });
    return () => { cancelled = true; };
  }, [loading, streakRevision, dashboardData.login]);

  // ── Points leaderboard fetch ────────────────────────────────────────────────
  useEffect(() => {
    if (loading) return;
    let cancelled = false;
    setPointsLoading(true);
    const params = new URLSearchParams();
    if (pointsFilter.from) params.set("from_date", pointsFilter.from);
    if (pointsFilter.to)   params.set("to_date",   pointsFilter.to);
    apiFetch(`/api/points-leaderboard?${params}`)
      .then((r) => r.ok ? r.json() : []).then((data) => { if (!cancelled) setPointsEntries(data); }).catch(console.error).finally(() => { if (!cancelled) setPointsLoading(false); });
    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, pointsFilter.from, pointsFilter.to, JSON.stringify(pointConfig), redemptionRevision]);

  // ── Analytics fetch (lazy — only once the tab is opened, refetches on paging/filtering) ──
  useEffect(() => {
    if (activeTab !== "analytics") return;
    let cancelled = false;
    setStreamRedemptionsLoading(true);
    const params = new URLSearchParams({ limit: String(STREAM_PAGE_SIZE), offset: String(streamOffset) });
    if (streamFilter.from) params.set("from_date", streamFilter.from);
    if (streamFilter.to)   params.set("to_date",   streamFilter.to);
    apiFetch(`/api/analytics/redemptions-per-stream?${params}`)
      .then((r) => (r.ok ? r.json() : { streams: [], total: 0 }))
      .then((res) => {
        if (cancelled) return;
        setStreamRedemptions(res.streams ?? []);
        setStreamTotal(res.total ?? 0);
      })
      .catch(console.error)
      .finally(() => { if (!cancelled) setStreamRedemptionsLoading(false); });
    return () => { cancelled = true; };
  }, [activeTab, streamOffset, streamFilter.from, streamFilter.to]);

  useEffect(() => {
    if (activeTab !== "analytics") return;
    let cancelled = false;
    setRewardPopularityLoading(true);
    const params = new URLSearchParams();
    if (rewardPopularityFilter.from) params.set("from_date", rewardPopularityFilter.from);
    if (rewardPopularityFilter.to)   params.set("to_date",   rewardPopularityFilter.to);
    apiFetch(`/api/analytics/reward-popularity?${params}`)
      .then((r) => (r.ok ? r.json() : []))
      .then((data) => { if (!cancelled) setRewardPopularity(data); })
      .catch(console.error)
      .finally(() => { if (!cancelled) setRewardPopularityLoading(false); });
    return () => { cancelled = true; };
  }, [activeTab, rewardPopularityFilter.from, rewardPopularityFilter.to]);

  // ── WebSocket ───────────────────────────────────────────────────────────────
  useEffect(() => {
    if (!dashboardData.broadcaster_id || wsRef.current) return;

    const ws = new WebSocket(
      `${API_BASE.replace("https", "wss")}/ws?user_id=${dashboardData.broadcaster_id}`
    );
    wsRef.current = ws;

    ws.onopen  = () => { console.log("WS connected"); ws.send("ping"); };
    ws.onclose = () => {
      console.log("WS disconnected");
      if (wsRef.current === ws) wsRef.current = null;
    };

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);

      if (msg.type === "redemption") {
        setRedemptionRevision((revision) => revision + 1);
        const r: Redemption = {
          user_name: msg.user_name, reward_title: msg.reward_title,
          redeemed_at: msg.redeemed_at, status: msg.status,
        };
        setRedemptions((prev) => [r, ...prev].slice(0, MAX_STORED));
        setRewards((prev) =>
          prev.some((reward) => reward.id === msg.reward_id)
            ? prev
            : [...prev, { id: msg.reward_id, title: r.reward_title }]
        );
      } else if (msg.type === "stream_online") {
        streakRequestVersion.current += 1;
        setStreakRevision((revision) => revision + 1);
        setStreamStatus({
          live: true, session_id: msg.session_id,
          started_at: msg.started_at, required_day: msg.required_day,
          scheduled_day: msg.scheduled_day,
        });
      } else if (msg.type === "streak_update") {
        // Invalidate older fetches before applying this live update.
        streakRequestVersion.current += 1;
        setStreakRevision((revision) => revision + 1);
        setStreaks((prev) => {
          const entry: StreakEntry = {
            user_name:      msg.user_name,
            streak:         msg.current_streak,
            longest_streak: msg.longest_streak,
            updated_at:     new Date().toISOString(),
          };
          const idx = prev.findIndex((s) => s.user_name === msg.user_name);
          const next = idx >= 0
            ? prev.map((s, i) => (i === idx ? entry : s))
            : [...prev, entry];
          return next.sort((a, b) => b.streak - a.streak);
        });
      } else if (msg.type === "stream_offline" || msg.type === "streaks_changed") {
        if (msg.type === "stream_offline") setStreamStatus({ live: false });
        streakRequestVersion.current += 1;
        setStreakRevision((revision) => revision + 1);
      }
    };

    return () => {
      ws.onmessage = null;
      ws.onopen = null;
      if (wsRef.current === ws) wsRef.current = null;
      ws.close();
    };
  }, [dashboardData.broadcaster_id]);

  // ── Schedule helpers ────────────────────────────────────────────────────────
  function toggleDay(day: string) {
    setSelectedDays((prev) => {
      const next = new Set(prev);
      if (next.has(day)) {
        next.delete(day);
        // Deselecting a day drops any window it had configured.
        setWindowDays((w) => { const n = new Set(w); n.delete(day); return n; });
        setSchedule((s) => s.map((d) => d.day === day ? { ...d, start: "", end: "" } : d));
      } else {
        next.add(day);
      }
      return next;
    });
  }

  function updateWindow(day: string, field: "start" | "end", value: string) {
    setSchedule((prev) => prev.map((d) => d.day === day ? { ...d, [field]: value } : d));
  }

  // Switch a day between all-day (default) and a start/end window.
  function setDayMode(day: string, mode: "all" | "window") {
    setWindowDays((prev) => {
      const next = new Set(prev);
      if (mode === "window") next.add(day);
      else next.delete(day);
      return next;
    });
    if (mode === "all") {
      // Clearing the window returns the day to "show up whenever".
      setSchedule((prev) => prev.map((d) => d.day === day ? { ...d, start: "", end: "" } : d));
    }
  }

  async function saveSchedule() {
    setScheduleLoading(true);
    setScheduleSaved(false);
    try {
      // Only send a window when BOTH times are set; otherwise the day is all-day.
      const selected = schedule
        .filter((d) => selectedDays.has(d.day))
        .map((d) => (d.start && d.end
          ? { day: d.day, start: d.start, end: d.end }
          : { day: d.day }));

      await apiFetch("/api/streak-schedule", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scheduled_days: selected, timezone: scheduleTz }),
      });
      setScheduleSaved(true);
      setTimeout(() => setScheduleSaved(false), 2500);
    } catch (e) {
      console.error(e);
    } finally {
      setScheduleLoading(false);
    }
  }

  // ── Streak reward config ────────────────────────────────────────────────────
  function openStreakConfig() {
    setPendingStreakReward(streakReward);
    setConfirmDialogOpen(true);
  }

  async function confirmStreakReward() {
    if (!pendingStreakReward) return;
    setStreakRewardSaving(true);
    try {
      await apiFetch("/api/streak-reward", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reward_id: pendingStreakReward }),
      });
      setStreakReward(pendingStreakReward);
    } catch (e) {
      console.error(e);
    } finally {
      setStreakRewardSaving(false);
      setConfirmDialogOpen(false);
      setPendingStreakReward(null);
    }
  }

  function cancelStreakReward() {
    setConfirmDialogOpen(false);
    setPendingStreakReward(null);
  }

  // ── Point config ────────────────────────────────────────────────────────────
  async function savePointConfig() {
    setPointConfigSaving(true);
    try {
      await apiFetch("/api/point-config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          reward_1st:    pendingConfig.reward_1st,
          reward_2nd:    pendingConfig.reward_2nd,
          reward_3rd:    pendingConfig.reward_3rd,
          reward_lurker: pendingConfig.reward_lurker,
        }),
      });
      setPointConfig(pendingConfig);
      setPointConfigOpen(false);
    } catch (e) {
      console.error(e);
    } finally {
      setPointConfigSaving(false);
    }
  }

  // ── Early returns ───────────────────────────────────────────────────────────
  if (loading) {
    return (
      <Box sx={{ display: "flex", alignItems: "center", justifyContent: "center", minHeight: "60vh" }}>
        <CircularProgress sx={{ color: "#8b7bff" }} />
      </Box>
    );
  }

  if (error) {
    return (
      <Box sx={{ maxWidth: 600, mx: "auto", mt: 6, px: 3 }}>
        <Alert severity="error" sx={{ background: "rgba(255,60,60,0.1)", color: "#ff8f8f", border: "1px solid rgba(255,60,60,0.3)" }}>
          {error}
        </Alert>
      </Box>
    );
  }

  const dialogPaperSx = {
    background: "#1a1330",
    border: "1px solid rgba(255,255,255,0.12)",
    borderRadius: "12px",
    color: "#f4ecff",
  };

  // ── Render ──────────────────────────────────────────────────────────────────
  return (
    <Box
      component="main"
      sx={{ maxWidth: "var(--content-width)", mx: "auto", px: 3, pt: 2.5, pb: 6 }}
    >
      {/* Inactivity disclaimer */}
      <Alert
        severity="info"
        sx={{ mb: 2.5, py: 0.25, fontSize: "13px", background: "rgba(139,123,255,0.1)", color: "#c5bcff", border: "1px solid rgba(139,123,255,0.3)", "& .MuiAlert-icon": { color: "#8b7bff" } }}
      >
        Tracking pauses automatically if you don't sign in or open this dashboard on Fwitz for 90 days.
        Streaming on Twitch doesn't count as activity. Tracking turns back on when you return.
      </Alert>

      {/* Page header */}
      <Stack
        direction="row"
        sx={{ mb: 2, pb: 2, borderBottom: "1px solid rgba(255,255,255,0.07)", alignItems: "center", justifyContent: "space-between" }}
      >
        <Box>
          <Typography variant="h4" sx={{ fontWeight: 700, color: "#f4ecff", fontSize: { xs: "20px", sm: "22px" } }}>
            {dashboardData.login || "Dashboard"}
          </Typography>
          {streamStatus.live && streamStatus.started_at && (
            <Typography sx={{ mt: 0.5, fontSize: "13px", color: "#a090c0" }}>
              Live since {new Date(streamStatus.started_at).toLocaleTimeString()}
              {streamStatus.required_day === false ? " · bonus stream" : streamStatus.scheduled_day ? ` · ${streamStatus.scheduled_day}` : ""}
            </Typography>
          )}
        </Box>
        <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
          <FormControlLabel
            labelPlacement="start"
            control={
              <Switch
                id="tracking-enabled"
                name="tracking-enabled"
                checked={trackingEnabled}
                disabled={trackingSaving}
                onChange={(e) => toggleTracking(e.target.checked)}
                sx={{
                  "& .MuiSwitch-switchBase.Mui-checked": { color: "#8b7bff" },
                  "& .MuiSwitch-switchBase.Mui-checked + .MuiSwitch-track": { backgroundColor: "#8b7bff" },
                }}
              />
            }
            label={trackingEnabled ? "Tracking on" : "Tracking off"}
            sx={{ m: 0, "& .MuiFormControlLabel-label": { fontSize: "13px", color: "#a090c0" } }}
          />
          {streamStatus.live && (
            <Chip
              label="LIVE"
              size="small"
              icon={
                <span style={{
                  width: 7, height: 7, borderRadius: "50%",
                  background: "#fff", animation: "pulse 1.2s infinite",
                  marginLeft: 8,
                }} />
              }
              sx={{
                background: "#ff4040", color: "#fff", fontWeight: 700,
                fontSize: "12px", height: 26,
                "& .MuiChip-icon": { color: "#fff" },
              }}
            />
          )}
        </Stack>
      </Stack>

      {(!trackingEnabled || trackingError) && (
        <Alert
          severity={trackingError ? "error" : "warning"}
          sx={{ mb: 2.5, py: 0.25, fontSize: "13px", background: "rgba(255,180,60,0.08)", color: "#ffd08f", border: "1px solid rgba(255,180,60,0.3)" }}
        >
          {trackingError || "Tracking is paused — new channel point redemptions and streams won't be recorded until you turn it back on."}
        </Alert>
      )}

      {/* Tab switcher */}
      <Tabs
        value={activeTab}
        onChange={(_, v: DashboardTab) => setActiveTab(v)}
        sx={{
          mb: 3,
          minHeight: 36,
          borderBottom: "1px solid rgba(255,255,255,0.07)",
          "& .MuiTabs-indicator": { background: "#8b7bff" },
        }}
      >
        <Tab
          label="Overview"
          value="overview"
          sx={{
            minHeight: 36, fontSize: "13px", fontWeight: 600, textTransform: "none",
            color: "#a090c0", "&.Mui-selected": { color: "#f4ecff" },
          }}
        />
        <Tab
          label="Analytics"
          value="analytics"
          sx={{
            minHeight: 36, fontSize: "13px", fontWeight: 600, textTransform: "none",
            color: "#a090c0", "&.Mui-selected": { color: "#f4ecff" },
          }}
        />
      </Tabs>

      {activeTab === "analytics" ? (
        <Stack spacing={2}>
          <RedemptionsPerStreamCard
            data={streamRedemptions}
            loading={streamRedemptionsLoading}
            offset={streamOffset}
            total={streamTotal}
            onOlder={() => setStreamOffset((o) => o + STREAM_PAGE_SIZE)}
            onNewer={() => setStreamOffset((o) => Math.max(0, o - STREAM_PAGE_SIZE))}
            filter={streamFilter}
            onFilterChange={(value) => { setStreamOffset(0); setStreamFilter(value); }}
          />
          <RewardPopularityCard
            data={rewardPopularity}
            loading={rewardPopularityLoading}
            filter={rewardPopularityFilter}
            onFilterChange={setRewardPopularityFilter}
          />
        </Stack>
      ) : (
      <Stack spacing={2}>
        {/* Leaderboard (points) — full width */}
        <SectionCard
          title="Leaderboard"
          action={
            <>
              <QuickDateFilter value={pointsFilter} onChange={setPointsFilter} />
              <Button
                size="small"
                variant="outlined"
                onClick={() => { setPendingConfig(pointConfig); setPointConfigOpen(true); }}
                sx={{
                  fontSize: "12px", borderColor: "rgba(139,123,255,0.4)",
                  color: "#c5bcff", ml: 1,
                  "&:hover": { borderColor: "#8b7bff", background: "rgba(139,123,255,0.08)" },
                }}
              >
                Configure
              </Button>
            </>
          }
        >
          {pointsLoading ? (
            <Box sx={{ display: "flex", justifyContent: "center", py: 2 }}>
              <CircularProgress size={24} sx={{ color: "#8b7bff" }} />
            </Box>
          ) : pointsEntries.length === 0 ? (
            <EmptyState message={
              pointConfig.reward_1st || pointConfig.reward_2nd || pointConfig.reward_3rd || pointConfig.reward_lurker || pointConfig.checkin
                ? "No points earned yet."
                : "Configure rewards to start tracking points."
            } />
          ) : (
            <List disablePadding>
              {pointsEntries.map((entry, i) => {
                const rank  = i + 1;
                const color = medalColors[rank] ?? "#8b7bff";
                const label = medalLabel[rank]  ?? `#${rank}`;
                return (
                  <ListItem
                    key={entry.user_name}
                    disableGutters
                    sx={{
                      px: 1, py: 0.75, borderRadius: "8px",
                      background: rank <= 3 ? `${color}12` : "transparent",
                      mb: 0.5,
                    }}
                  >
                    <Typography sx={{ width: 32, fontSize: "12px", fontWeight: 700, color, flexShrink: 0 }}>
                      {label}
                    </Typography>
                    <ListItemText
                      primary={entry.user_name}
                      slotProps={{
                        primary: { sx: { fontSize: "14px", fontWeight: 600, color: "#f4ecff" } },
                      }}
                    />
                    <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
                      <Typography sx={{ fontSize: "11px", color: "#6a5c80", display: "flex", gap: 1 }}>
                        {entry.count_1st     > 0 && <span><span role="img" aria-label="1st place">🥇</span>×{entry.count_1st}</span>}
                        {entry.count_2nd     > 0 && <span><span role="img" aria-label="2nd place">🥈</span>×{entry.count_2nd}</span>}
                        {entry.count_3rd     > 0 && <span><span role="img" aria-label="3rd place">🥉</span>×{entry.count_3rd}</span>}
                        {entry.count_lurker  > 0 && <span><span role="img" aria-label="Lurker redemptions">👀</span>×{entry.count_lurker}</span>}
                        {entry.count_checkin > 0 && <span><span role="img" aria-label="Check-ins">✓</span>×{entry.count_checkin}</span>}
                      </Typography>
                      <Typography sx={{ fontSize: "14px", fontWeight: 700, color }}>
                        {entry.total_points}pts
                      </Typography>
                    </Stack>
                  </ListItem>
                );
              })}
            </List>
          )}
        </SectionCard>

        {/* Middle row — Redemption Tracker + Watch Streaks */}
        <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", md: "1fr 1fr" }, gap: 2 }}>

          {/* Redemption Tracker */}
          <SectionCard
            title="Redemption Tracker"
            action={<RewardDropdown value={lbReward} options={rewards} onChange={setLbReward} />}
          >
            <Box sx={{ mb: 1.5 }}>
              <QuickDateFilter value={lbFilter} onChange={setLbFilter} />
            </Box>
            {lbLoading ? (
              <Box sx={{ display: "flex", justifyContent: "center", py: 2 }}>
                <CircularProgress size={24} sx={{ color: "#8b7bff" }} />
              </Box>
            ) : leaderboard.length === 0 ? (
              <EmptyState message="No data yet." />
            ) : (
              <List disablePadding>
                {leaderboard.map((entry, i) => {
                  const rank  = i + 1;
                  const color = medalColors[rank] ?? "#8b7bff";
                  const label = medalLabel[rank]  ?? `#${rank}`;
                  return (
                    <ListItem
                      key={entry.user_name}
                      disableGutters
                      sx={{
                        px: 1, py: 0.75, borderRadius: "8px",
                        background: rank <= 3 ? `${color}12` : "transparent",
                        mb: 0.5,
                      }}
                    >
                      <Typography sx={{ width: 32, fontSize: "12px", fontWeight: 700, color, flexShrink: 0 }}>
                        {label}
                      </Typography>
                      <ListItemText
                        primary={entry.user_name}
                        slotProps={{
                          primary: { sx: { fontSize: "14px", fontWeight: 600, color: "#f4ecff" } },
                        }}
                      />
                      <Typography sx={{ fontSize: "14px", fontWeight: 700, color }}>
                        {entry.count}
                      </Typography>
                    </ListItem>
                  );
                })}
              </List>
            )}
          </SectionCard>

          {/* Watch Streaks */}
          <SectionCard
            title="Watch Streaks"
            action={
              <>
                {streakReward && (
                  <Typography sx={{ fontSize: "12px", color: "#a090c0", maxWidth: 120, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {rewards.find((r) => r.id === streakReward)?.title ?? streakReward}
                  </Typography>
                )}
                <Button
                  size="small"
                  variant="outlined"
                  onClick={openStreakConfig}
                  sx={{
                    fontSize: "12px", borderColor: "rgba(139,123,255,0.4)",
                    color: "#c5bcff",
                    "&:hover": { borderColor: "#8b7bff", background: "rgba(139,123,255,0.08)" },
                  }}
                >
                  Configure
                </Button>
              </>
            }
          >
            {streakLoading ? (
              <Box sx={{ display: "flex", justifyContent: "center", py: 2 }}>
                <CircularProgress size={24} sx={{ color: "#8b7bff" }} />
              </Box>
            ) : streaks.length === 0 ? (
              <EmptyState message="No check-ins yet." />
            ) : (
              <List disablePadding>
                {streaks.map((entry, i) => {
                  const streakColor =
                    entry.streak >= 20 ? "#FFD700" :
                    entry.streak >= 10 ? "#ff8f8f" :
                    entry.streak >= 5  ? "#8b7bff" : "#cbbce4";
                  return (
                    <ListItem
                      key={entry.user_name}
                      disableGutters
                      sx={{ px: 1, py: 0.75, borderRadius: "8px", mb: 0.5 }}
                    >
                      <Typography sx={{ width: 28, fontSize: "12px", color: "#a090c0", flexShrink: 0 }}>
                        #{i + 1}
                      </Typography>
                      <ListItemText
                        primary={entry.user_name}
                        slotProps={{
                          primary: { sx: { fontSize: "14px", fontWeight: 600, color: "#f4ecff" } },
                        }}
                      />
                      <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
                        <Typography sx={{ fontSize: "13px", fontWeight: 700, color: streakColor }}>
                          current: {entry.streak}
                        </Typography>
                        <Typography sx={{ fontSize: "12px", color: "#a090c0" }}>
                          best: {entry.longest_streak}
                        </Typography>
                      </Stack>
                    </ListItem>
                  );
                })}
              </List>
            )}
            <StreamCorrections paperSx={dialogPaperSx} />
            <StreakRecovery paperSx={dialogPaperSx} />
            <StreakRules />
          </SectionCard>
        </Box>

        {/* Stream Schedule */}
        {scheduleSupported && (
          <SectionCard
            title="Stream Schedule"
            action={
              <Button
                size="small"
                variant="outlined"
                onClick={saveSchedule}
                disabled={scheduleLoading}
                sx={{
                  fontSize: "12px",
                  borderColor: scheduleSaved ? "#50c878" : "rgba(139,123,255,0.4)",
                  color: scheduleSaved ? "#50c878" : "#c5bcff",
                  "&:hover": {
                    borderColor: scheduleSaved ? "#50c878" : "#8b7bff",
                    background: scheduleSaved ? "rgba(80,200,120,0.08)" : "rgba(139,123,255,0.08)",
                  },
                }}
              >
                {scheduleLoading ? "Saving..." : scheduleSaved ? "Saved!" : "Save"}
              </Button>
            }
          >
            <Stack spacing={1.5}>
              <Stack direction="row" sx={{ flexWrap: "wrap", gap: 1 }}>
                {DAYS.map((day) => {
                  const active = selectedDays.has(day);
                  return (
                    <Button
                      key={day}
                      size="small"
                      variant={active ? "contained" : "outlined"}
                      onClick={() => toggleDay(day)}
                      sx={{
                        fontSize: "12px", fontWeight: 600, minWidth: 48,
                        borderColor: active ? "#8b7bff" : "rgba(255,255,255,0.1)",
                        background: active ? "rgba(139,123,255,0.25)" : "rgba(255,255,255,0.03)",
                        color: active ? "#c5bcff" : "#6a5c80",
                        boxShadow: "none",
                        "&:hover": {
                          background: active ? "rgba(139,123,255,0.35)" : "rgba(255,255,255,0.06)",
                          boxShadow: "none",
                        },
                      }}
                    >
                      {day}
                    </Button>
                  );
                })}
              </Stack>

              {DAYS.filter((d) => selectedDays.has(d)).length > 0 && (
                <Stack spacing={1} sx={{ pt: 0.5 }}>
                  {DAYS.filter((d) => selectedDays.has(d)).map((day) => {
                    const entry = schedule.find((s) => s.day === day);
                    const isWindow = windowDays.has(day);
                    const timeInputSx: React.CSSProperties = {
                      background: "rgba(255,255,255,0.05)",
                      border: "1px solid rgba(255,255,255,0.1)",
                      color: "#f4ecff", borderRadius: "6px",
                      padding: "3px 7px", fontSize: "12px",
                    };
                    const modeBtnSx = (on: boolean) => ({
                      fontSize: "11px", fontWeight: 600, minWidth: 0, px: 1, py: 0.25,
                      lineHeight: 1.4, textTransform: "none" as const, boxShadow: "none",
                      borderColor: on ? "#8b7bff" : "rgba(255,255,255,0.1)",
                      background: on ? "rgba(139,123,255,0.25)" : "rgba(255,255,255,0.03)",
                      color: on ? "#c5bcff" : "#6a5c80",
                      "&:hover": { background: on ? "rgba(139,123,255,0.35)" : "rgba(255,255,255,0.06)", boxShadow: "none" },
                    });
                    return (
                      <Stack key={day} direction="row" spacing={1} sx={{ alignItems: "center", flexWrap: "wrap" }}>
                        <Typography sx={{ fontSize: "12px", fontWeight: 600, color: "#c5bcff", width: 28 }}>
                          {day}
                        </Typography>
                        <Stack direction="row" spacing={0.5}>
                          <Button size="small" variant="outlined" onClick={() => setDayMode(day, "all")} sx={modeBtnSx(!isWindow)}>
                            All day
                          </Button>
                          <Button size="small" variant="outlined" onClick={() => setDayMode(day, "window")} sx={modeBtnSx(isWindow)}>
                            Set window
                          </Button>
                        </Stack>
                        {isWindow && (
                          <Stack direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
                            <input
                              type="time"
                              id={`window-start-${day}`}
                              name={`window-start-${day}`}
                              value={entry?.start ?? ""}
                              onChange={(e) => updateWindow(day, "start", e.target.value)}
                              style={timeInputSx}
                              aria-label={`${day} window start time`}
                            />
                            <Typography sx={{ fontSize: "12px", color: "#6a5c80" }}>→</Typography>
                            <input
                              type="time"
                              id={`window-end-${day}`}
                              name={`window-end-${day}`}
                              value={entry?.end ?? ""}
                              onChange={(e) => updateWindow(day, "end", e.target.value)}
                              style={timeInputSx}
                              aria-label={`${day} window end time`}
                            />
                          </Stack>
                        )}
                      </Stack>
                    );
                  })}
                  <Typography sx={{ fontSize: "11px", color: "#6a5c80", pt: 0.25 }}>
                    Times are in {scheduleTz}. “All day” makes each qualifying broadcast that day scheduled. A window applies when you are live during it. Viewers check in once per broadcast; missed scheduled broadcasts can break streaks after the 30-minute reconnect window closes. Skipping bonus broadcasts has no penalty.
                  </Typography>
                </Stack>
              )}
            </Stack>
          </SectionCard>
        )}

        {/* Recent Redemptions */}
        <SectionCard
          title="Recent Redemptions"
          action={
            <Typography sx={{ fontSize: "12px", color: "#6a5c80" }}>
              {redemptions.length} / {MAX_STORED}
            </Typography>
          }
        >
          <Box aria-live="polite" aria-atomic="false">
            {redemptions.length === 0 ? (
              <EmptyState message="No redemptions yet." />
            ) : (
              <Box sx={{ overflowY: "auto", maxHeight: `${VISIBLE_COUNT * 38}px` }}>
                <List disablePadding>
                  {redemptions.map((r, i) => (
                    <ListItem
                      key={`${r.redeemed_at}-${r.user_name}-${r.reward_title}`}
                      disableGutters
                      sx={{
                        px: 1, py: 0.75, borderRadius: "6px",
                        background: i % 2 === 0 ? "rgba(255,255,255,0.02)" : "transparent",
                      }}
                    >
                      <Typography sx={{ width: 140, fontSize: "13px", fontWeight: 600, color: "#f4ecff", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flexShrink: 0 }}>
                        {r.user_name}
                      </Typography>
                      <ListItemText
                        primary={r.reward_title}
                        slotProps={{
                          primary: { sx: { fontSize: "13px", color: "#cbbce4", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } },
                        }}
                      />
                      <Typography sx={{ fontSize: "12px", color: "#6a5c80", whiteSpace: "nowrap", flexShrink: 0 }}>
                        {new Date(r.redeemed_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                      </Typography>
                    </ListItem>
                  ))}
                </List>
              </Box>
            )}
          </Box>
        </SectionCard>
      </Stack>
      )}

      {/* Point config dialog */}
      <Dialog
        open={pointConfigOpen}
        onClose={() => setPointConfigOpen(false)}
        slotProps={{ paper: { sx: dialogPaperSx } }}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle sx={{ color: "#f4ecff", fontWeight: 700, pb: 1 }}>
          Configure Leaderboard Rewards
        </DialogTitle>
        <Divider sx={{ borderColor: "rgba(255,255,255,0.1)" }} />
        <DialogContent sx={{ pt: 2 }}>
          <Typography sx={{ mb: 2, fontSize: "13px", color: "#6a5c80" }}>
            Assign your channel point rewards to each placement. Check-in uses the reward configured in Watch Streaks.
          </Typography>
          {(["reward_1st", "reward_2nd", "reward_3rd", "reward_lurker"] as const).map((key, i) => {
            const labels = [
              { emoji: "🥇", text: "1st Place (3 pts)" },
              { emoji: "🥈", text: "2nd Place (2 pts)" },
              { emoji: "🥉", text: "3rd Place (1 pt)" },
              { emoji: "👀", text: "Lurker (0.5 pts)" },
            ];
            return (
              <Box key={key} sx={{ mb: 2 }}>
                <Typography sx={{ mb: 0.5, fontSize: "13px", fontWeight: 600, color: "#c5bcff" }}>
                  <span aria-hidden="true">{labels[i].emoji}</span> {labels[i].text}
                </Typography>
                <RewardDropdown
                  value={pendingConfig[key] ?? ""}
                  options={rewards}
                  onChange={(v) => setPendingConfig((prev) => ({ ...prev, [key]: v || null }))}
                />
              </Box>
            );
          })}
          <Box sx={{ p: 1.5, borderRadius: "8px", background: "rgba(255,255,255,0.03)", border: "1px solid rgba(255,255,255,0.06)" }}>
            <Typography sx={{ fontSize: "12px", color: "#6a5c80" }}>
              <span aria-hidden="true">✓</span> Check-in (1 pt):{" "}
              <span style={{ color: "#c5bcff" }}>
                {pointConfig.checkin
                  ? (rewards.find((r) => r.id === pointConfig.checkin)?.title ?? pointConfig.checkin)
                  : "not configured"}
              </span>
              {!pointConfig.checkin && " — set in Watch Streaks"}
            </Typography>
          </Box>
        </DialogContent>
        <Divider sx={{ borderColor: "rgba(255,255,255,0.1)" }} />
        <DialogActions sx={{ px: 3, py: 2, gap: 1 }}>
          <Button
            onClick={() => setPointConfigOpen(false)}
            sx={{ color: "#a090c0", borderColor: "rgba(255,255,255,0.12)" }}
            variant="outlined"
          >
            Cancel
          </Button>
          <Button
            onClick={savePointConfig}
            disabled={pointConfigSaving}
            variant="contained"
            sx={{ background: "rgba(139,123,255,0.3)", color: "#c5bcff", border: "1px solid #8b7bff", boxShadow: "none", "&:hover": { background: "rgba(139,123,255,0.45)", boxShadow: "none" } }}
          >
            {pointConfigSaving ? "Saving..." : "Save"}
          </Button>
        </DialogActions>
      </Dialog>

      {/* Post-login inactivity notice */}
      <Dialog
        open={trackingNoticeOpen}
        onClose={() => setTrackingNoticeOpen(false)}
        slotProps={{ paper: { sx: dialogPaperSx } }}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle sx={{ color: "#f4ecff", fontWeight: 700, pb: 1 }}>
          Keep tracking active
        </DialogTitle>
        <Divider sx={{ borderColor: "rgba(255,255,255,0.1)" }} />
        <DialogContent sx={{ pt: 2 }}>
          <Typography sx={{ mb: 1.5, fontSize: "13px", color: "#a090c0", lineHeight: 1.6 }}>
            Fwitz tracks your channel point redemptions and streams automatically while tracking is on.
          </Typography>
          <Typography sx={{ mb: 1.5, fontSize: "13px", color: "#a090c0", lineHeight: 1.6 }}>
            If you don't sign in or open this dashboard on Fwitz for <strong>90 days</strong>, tracking pauses
            automatically. Streaming on Twitch doesn't count as activity. Only visiting Fwitz does.
          </Typography>
          <Typography sx={{ fontSize: "13px", color: "#a090c0", lineHeight: 1.6 }}>
            Coming back turns tracking on again. You can also turn it on or off yourself with the
            switch at the top of the dashboard.
          </Typography>
        </DialogContent>
        <Divider sx={{ borderColor: "rgba(255,255,255,0.1)" }} />
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button
            onClick={() => setTrackingNoticeOpen(false)}
            variant="contained"
            sx={{ background: "rgba(139,123,255,0.3)", color: "#c5bcff", border: "1px solid #8b7bff", boxShadow: "none", "&:hover": { background: "rgba(139,123,255,0.45)", boxShadow: "none" } }}
          >
            Got it
          </Button>
        </DialogActions>
      </Dialog>

      {/* Confirm streak reward dialog */}
      <Dialog
        open={confirmDialogOpen}
        onClose={cancelStreakReward}
        slotProps={{ paper: { sx: dialogPaperSx } }}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle sx={{ color: "#f4ecff", fontWeight: 700, pb: 1 }}>
          Configure check-in reward
        </DialogTitle>
        <Divider sx={{ borderColor: "rgba(255,255,255,0.1)" }} />
        <DialogContent sx={{ pt: 2 }}>
          {streamStatus.live && (
            <Alert
              severity="warning"
              sx={{ mb: 2, background: "rgba(255,60,60,0.1)", color: "#ff8f8f", border: "1px solid rgba(255,60,60,0.3)", "& .MuiAlert-icon": { color: "#ff8f8f" } }}
            >
              You are currently live. Changing this reward mid-stream may affect your viewers' watch streaks.
            </Alert>
          )}
          <Typography sx={{ mb: 2, fontSize: "13px", color: "#a090c0", lineHeight: 1.6 }}>
            Only this redemption will count toward viewer streaks. Streaks are global — changing this reward will not reset existing streaks.
          </Typography>
          <RewardDropdown
            value={pendingStreakReward ?? ""}
            options={rewards}
            onChange={(v) => setPendingStreakReward(v || null)}
          />
        </DialogContent>
        <Divider sx={{ borderColor: "rgba(255,255,255,0.1)" }} />
        <DialogActions sx={{ px: 3, py: 2, gap: 1 }}>
          <Button
            onClick={cancelStreakReward}
            sx={{ color: "#a090c0", borderColor: "rgba(255,255,255,0.12)" }}
            variant="outlined"
          >
            Cancel
          </Button>
          <Button
            onClick={confirmStreakReward}
            disabled={streakRewardSaving}
            variant="contained"
            sx={{ background: "rgba(139,123,255,0.3)", color: "#c5bcff", border: "1px solid #8b7bff", boxShadow: "none", "&:hover": { background: "rgba(139,123,255,0.45)", boxShadow: "none" } }}
          >
            {streakRewardSaving ? "Saving..." : "Confirm"}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}
