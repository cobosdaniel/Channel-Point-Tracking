import { useStreamStatus } from "../lib/useStreamStatus";
import { filterButtonSx } from "../theme";
import { lazy, Suspense, useEffect, useState, useRef } from "react";
import { Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { HistoryPanel } from "../components/RedemptionHistory";
import Overview from "../components/Overview";
import { historyTime } from "../lib/redemptionHistory";
import type { Filters } from "../lib/redemptionHistory";
import StreamCorrections from "../components/StreamCorrections";
import StreakRecovery from "../components/StreakRecovery";
import StreakRules from "../components/StreakRules";
import { apiFetch } from "../lib/apiFetch";
import RewardDropdown from "../components/RewardDropdown";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import Paper from "@mui/material/Paper";
import Divider from "@mui/material/Divider";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import Alert from "@mui/material/Alert";
import Switch from "@mui/material/Switch";
import FormControlLabel from "@mui/material/FormControlLabel";

const API_BASE = import.meta.env.VITE_API_URL;

const MAX_STORED = 50;
const Analytics = lazy(() => import("../components/Analytics"));

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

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

type ScheduleDay = {
  day:   string;
  start: string;
  end:   string;
};

type HistoryLink = { filters: Filters; snapshot: string };

export default function Dashboard() {
  const wsRef = useRef<WebSocket | null>(null);
  const { section = "overview" } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const drilldown: HistoryLink | undefined = section === "history" ? location.state?.analytics : undefined;
  const [saveError, setSaveError] = useState("");

  function openHistory(filters: Filters, snapshot: string) {
    navigate("/dashboard/history", { state: { analytics: { filters, snapshot } } });
  }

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
      // sessionStorage unavailable — tracking help is also in Settings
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
  const [rewardStatus, setRewardStatus] = useState<"loading" | "ready" | "error">("loading");

  const [lbReward,    setLbReward]    = useState("");
  const [streakReward,  setStreakReward]  = useState("");
  const [streaks,       setStreaks]       = useState<StreakEntry[]>([]);
  const [streakLoading, setStreakLoading] = useState(false);
  const [streakRevision, setStreakRevision] = useState(0);
  const { status: streamStatus, loading: statusLoading } = useStreamStatus(dashboardData.login, streakRevision);
  const [redemptionRevision, setRedemptionRevision] = useState(0);
  const streakRequestVersion = useRef(0);

  const [pendingStreakReward,   setPendingStreakReward]   = useState<string | null>(null);
  const [confirmDialogOpen,     setConfirmDialogOpen]     = useState(false);
  const [streakRewardSaving,    setStreakRewardSaving]    = useState(false);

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

  // ── Initial fetch ───────────────────────────────────────────────────────────
  useEffect(() => {
    async function init() {
      try {
        const [dashRes, redRes] = await Promise.all([
          apiFetch("/api/dashboard"),
          apiFetch("/api/redemptions"),
        ]);

        if (!dashRes.ok) {
          throw new Error(dashRes.status === 401 ? "You are not logged in." : "Failed to load dashboard.");
        }

        const dashData           = await dashRes.json();
        const redData: Redemption[] = redRes.ok ? await redRes.json() : [];

        setDashboardData(dashData);
        setTrackingEnabled(dashData.tracking_enabled ?? true);
        setRedemptions(redData.slice(0, MAX_STORED));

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
          setStreakReward(configured ?? "");
        } else {
          setStreakReward("");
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
          if (schedData.timezone && !historyTime(schedData.timezone).warning) setScheduleTz(schedData.timezone);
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

  // Only the tracker and settings need Twitch's current catalog. Historical
  // reports can open even when the Twitch request is slow or unavailable.
  const needsCatalog = section === "overview" || section === "settings";
  useEffect(() => {
    if (!needsCatalog || rewardStatus !== "loading") return;
    const controller = new AbortController();
    const { signal } = controller;
    apiFetch("/api/rewards", { signal }).then(async response => {
      if (!response.ok) throw new Error();
      const catalog: Reward[] = await response.json();
      if (signal.aborted) return;
      setRewards(previous => [...catalog, ...previous.filter(r => !catalog.some(item => item.id === r.id))]);
      setLbReward(id => id || catalog[0]?.id || "");
      setRewardStatus("ready");
    }).catch(() => {
      if (!signal.aborted) setRewardStatus("error");
    });
    return () => controller.abort();
  }, [needsCatalog, rewardStatus]);

  // ── Streaks fetch ───────────────────────────────────────────────────────────
  useEffect(() => {
    if (loading || !dashboardData.login) return;
    let cancelled = false;
    const version = ++streakRequestVersion.current;
    setStreakLoading(true);
    apiFetch("/api/streaks").then((r) => r.ok ? r.json() : [])
      .then(data => {
        if (!cancelled && version === streakRequestVersion.current) {
          setStreaks(data);
        }
      })
      .catch(console.error)
      .finally(() => { if (!cancelled && version === streakRequestVersion.current) setStreakLoading(false); });
    return () => { cancelled = true; };
  }, [loading, streakRevision, dashboardData.login]);

  // Coalesce bursts of events before updating the summary and both rankings.
  const [overviewRevision, setOverviewRevision] = useState(0);
  useEffect(() => {
    if (section !== "overview" || !(redemptionRevision || streakRevision)) return;
    const timer = setTimeout(() => setOverviewRevision(value => value + 1), 350);
    return () => clearTimeout(timer);
  }, [redemptionRevision, streakRevision, section]);

  // ── WebSocket ───────────────────────────────────────────────────────────────
  useEffect(() => {
    if (!dashboardData.broadcaster_id || wsRef.current) return;

    const ws = new WebSocket(
      `${API_BASE.replace(/^http/, "ws")}/ws?user_id=${dashboardData.broadcaster_id}`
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
      } else if (msg.type === "stream_online" || msg.type === "stream_offline" || msg.type === "streaks_changed") {
        // Recheck Twitch status instead of trusting a potentially delayed socket event.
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

      setSaveError("");
      const response = await apiFetch("/api/streak-schedule", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scheduled_days: selected, timezone: scheduleTz }),
      });
      if (!response.ok) throw new Error();
      setScheduleSaved(true);
      setOverviewRevision(value => value + 1);
      setTimeout(() => setScheduleSaved(false), 2500);
    } catch {
      setSaveError("Could not save your schedule. Please try again.");
    } finally {
      setScheduleLoading(false);
    }
  }

  // ── Streak reward config ────────────────────────────────────────────────────
  function openStreakConfig() {
    setPendingStreakReward(streakReward || null);
    setConfirmDialogOpen(true);
  }

  async function confirmStreakReward() {
    if (!pendingStreakReward) return;
    setStreakRewardSaving(true);
    try {
      setSaveError("");
      const response = await apiFetch("/api/streak-reward", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reward_id: pendingStreakReward }),
      });
      if (!response.ok) throw new Error();
      setStreakReward(pendingStreakReward);
      setPointConfig(previous => ({ ...previous, checkin: pendingStreakReward }));
      setOverviewRevision(value => value + 1);
    } catch {
      setSaveError("Could not save your streak reward. Please try again.");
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
      setSaveError("");
      const response = await apiFetch("/api/point-config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          reward_1st:    pendingConfig.reward_1st,
          reward_2nd:    pendingConfig.reward_2nd,
          reward_3rd:    pendingConfig.reward_3rd,
          reward_lurker: pendingConfig.reward_lurker,
        }),
      });
      if (!response.ok) throw new Error();
      setPointConfig(pendingConfig);
      setPointConfigOpen(false);
      setOverviewRevision(value => value + 1);
    } catch {
      setPointConfigOpen(false);
      setSaveError("Could not save your point settings. Please try again.");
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

  if (!["overview", "analytics", "history", "settings"].includes(section)) {
    return <Navigate to="/dashboard" replace />;
  }

  const streakActions = (
    <div className="streak-actions">
      <StreamCorrections />
      <StreakRecovery />
      <StreakRules />
    </div>
  );

  return (
    <main className="studio-main">
      <header className="channel-heading">
        <div className="channel-identity">
          <h1 className="hero-title">{dashboardData.login}</h1>
          <span role="status" className={streamStatus.live ? "channel-status online" : "channel-status"}>
            {statusLoading ? "Checking status…" : streamStatus.live === true ? "LIVE" : streamStatus.live === false ? "OFFLINE" : "Status unavailable"}
          </span>
          {streamStatus.live && streamStatus.started_at && (
            <span className="stream-start">
              Live since {new Date(streamStatus.started_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: scheduleTz })}
              {streamStatus.required_day === false ? " · bonus stream" : streamStatus.scheduled_day ? " · " + streamStatus.scheduled_day : ""}
            </span>
          )}
        </div>
        <FormControlLabel labelPlacement="start" sx={{ m: 0, gap: 0.5, "& .MuiTypography-root": { fontSize: 13 } }}
          control={<Switch size="small" id="tracking-enabled" name="tracking-enabled" checked={trackingEnabled}
            disabled={trackingSaving} onChange={e => toggleTracking(e.target.checked)} />}
          label={trackingEnabled ? "Tracking on" : "Tracking off"} />
      </header>
      {(!trackingEnabled || trackingError) && (
        <Alert severity={trackingError ? "error" : "warning"} sx={{ mb: 2 }}>
          {trackingError || "Tracking is paused. Turn it on to record new streams and redemptions."}
        </Alert>
      )}
      {needsCatalog && rewardStatus === "error" && (
        <Alert severity="warning" sx={{ mb: 2 }} action={<Button onClick={() => setRewardStatus("loading")}>Retry</Button>}>
          Couldn’t load your current Twitch rewards. Saved history and analytics are still available.
        </Alert>
      )}
      {section === "overview" && (
        <Overview revision={overviewRevision} zone={scheduleTz} redemptions={redemptions}
          liveSession={streamStatus.live ? streamStatus.session_id : undefined}
          rewardId={lbReward} rewardSelect={rewardStatus === "loading" ? <span role="status">Loading rewards…</span>
            : <RewardDropdown value={lbReward} options={rewards} onChange={setLbReward} />}
          streaks={streaks} streakLoading={streakLoading} streakActions={streakActions}
          configured={Object.values(pointConfig).some(Boolean)} />
      )}
      {(section === "analytics" || drilldown) && (
        <div hidden={section !== "analytics"}>
          <Suspense fallback={<p role="status">Loading analytics…</p>}>
            <Analytics onHistory={openHistory} />
          </Suspense>
        </div>
      )}
      {section === "history" && (
        <HistoryPanel key={location.key} liveSession={streamStatus.live ? streamStatus.session_id : undefined}
          initialFilters={drilldown?.filters} initialSnapshot={drilldown?.snapshot}
          backToAnalytics={drilldown ? () => navigate(-1) : undefined} />
      )}
      {section === "settings" && (
        <div className="studio-settings">
          <h2 className="studio-title">Channel settings</h2>
          {saveError && <Alert severity="error" onClose={() => setSaveError("")}>{saveError}</Alert>}
          <div className="settings-grid">
            <Paper component="section" elevation={0} className="studio-card">
              <div className="studio-section-heading">
                <h2>Leaderboard points</h2>
                <Button disabled={rewardStatus !== "ready"} onClick={() => { setPendingConfig(pointConfig); setPointConfigOpen(true); }}>Configure points</Button>
              </div>
              <dl className="point-mappings">
                {([["reward_1st", "1st place"], ["reward_2nd", "2nd place"], ["reward_3rd", "3rd place"],
                  ["reward_lurker", "Lurker"], ["checkin", "Check-in"]] as const).map(([key, label]) => (
                  <div key={key}><dt>{label}</dt><dd>{rewards.find(r => r.id === pointConfig[key])?.title ??
                    (pointConfig[key] ? "Reward unavailable" : "Not assigned")}</dd></div>
                ))}
              </dl>
            </Paper>
            <Paper component="section" elevation={0} className="studio-card">
              <div className="studio-section-heading">
                <h2>Watch streaks</h2>
                <Button disabled={rewardStatus !== "ready"} onClick={openStreakConfig}>Choose reward</Button>
              </div>
              <p className="studio-note">Check-in reward</p>
              <strong>{rewards.find(r => r.id === streakReward)?.title ?? (streakReward ? "Reward unavailable" : "Not assigned")}</strong>
              {streakActions}
            </Paper>
          </div>
        {/* Stream Schedule */}
        {scheduleSupported && (
          <Paper component="section" elevation={0} className="studio-card">
            <div className="studio-section-heading">
              <h2>Stream Schedule</h2>
              <Button
                size="small"
                variant="outlined"
                onClick={saveSchedule}
                disabled={scheduleLoading}
                color={scheduleSaved ? "success" : "primary"}
              >
                {scheduleLoading ? "Saving..." : scheduleSaved ? "Saved!" : "Save"}
              </Button>
            </div>
            <p className="studio-note">Select the days you normally stream. Times use {scheduleTz}.</p>
            <Stack spacing={1.5}>
              <Stack direction="row" sx={{ flexWrap: "wrap", gap: 1 }}>
                {DAYS.map((day) => {
                  const active = selectedDays.has(day);
                  return (
                    <Button
                      key={day}
                      size="small"
                      variant={active ? "contained" : "outlined"}
                      aria-pressed={active}
                      onClick={() => toggleDay(day)}
                      sx={{ ...filterButtonSx, minWidth: 48 }}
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
                    return (
                      <Stack key={day} direction="row" sx={{ alignItems: "center", flexWrap: "wrap", gap: 1 }}>
                        <Typography sx={{ fontSize: "12px", fontWeight: 600, color: "primary.main", width: 28 }}>
                          {day}
                        </Typography>
                        <Stack direction="row" spacing={0.5}>
                          <Button variant={!isWindow ? "contained" : "outlined"} aria-pressed={!isWindow} onClick={() => setDayMode(day, "all")} sx={filterButtonSx}>
                            All day
                          </Button>
                          <Button variant={isWindow ? "contained" : "outlined"} aria-pressed={isWindow} onClick={() => setDayMode(day, "window")} sx={filterButtonSx}>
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
                              className="schedule-time"
                              aria-label={`${day} window start time`}
                            />
                            <Typography sx={{ fontSize: "12px", color: "text.secondary" }}>→</Typography>
                            <input
                              type="time"
                              id={`window-end-${day}`}
                              name={`window-end-${day}`}
                              value={entry?.end ?? ""}
                              onChange={(e) => updateWindow(day, "end", e.target.value)}
                              className="schedule-time"
                              aria-label={`${day} window end time`}
                            />
                          </Stack>
                        )}
                      </Stack>
                    );
                  })}
                  <Typography sx={{ fontSize: "13px", color: "text.secondary", pt: 0.25 }}>
                    “All day” makes each qualifying broadcast that day scheduled. A window applies when you are live during it. Viewers check in once per broadcast; missed scheduled broadcasts can break streaks after the 30-minute reconnect window closes. Skipping bonus broadcasts has no penalty.
                  </Typography>
                </Stack>
              )}
            </Stack>
          </Paper>
        )}

          <Paper component="section" elevation={0} className="studio-card">
            <h2>Activity and tracking</h2>
            <p className="studio-note">Use the tracking switch above to pause or resume recording. After 90 days without opening your dashboard, tracking pauses automatically. Streaming on Twitch does not reset that timer.</p>
          </Paper>
        </div>
      )}

      {/* Point config dialog */}
      <Dialog
        open={pointConfigOpen}
        onClose={() => setPointConfigOpen(false)}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle sx={{ pb: 1 }}>
          Configure Leaderboard Rewards
        </DialogTitle>
        <Divider sx={{ borderColor: "rgba(255,255,255,0.1)" }} />
        <DialogContent sx={{ pt: 2 }}>
          <Typography sx={{ mb: 2, fontSize: "13px", color: "text.secondary" }}>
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
                <Typography sx={{ mb: 0.5, fontSize: "13px", fontWeight: 600, color: "primary.main" }}>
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
            <Typography sx={{ fontSize: "12px", color: "text.secondary" }}>
              <span aria-hidden="true">✓</span> Check-in (1 pt):{" "}
              <span style={{ color: "var(--accent)" }}>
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
            variant="outlined"
          >
            Cancel
          </Button>
          <Button
            onClick={savePointConfig}
            disabled={pointConfigSaving}
            variant="contained"
          >
            {pointConfigSaving ? "Saving..." : "Save"}
          </Button>
        </DialogActions>
      </Dialog>

      {/* Post-login inactivity notice */}
      <Dialog
        open={trackingNoticeOpen}
        onClose={() => setTrackingNoticeOpen(false)}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle sx={{ pb: 1 }}>
          Keep tracking active
        </DialogTitle>
        <Divider sx={{ borderColor: "rgba(255,255,255,0.1)" }} />
        <DialogContent sx={{ pt: 2 }}>
          <Typography sx={{ mb: 1.5, fontSize: "13px", color: "text.secondary", lineHeight: 1.6 }}>
            Fwitz tracks your channel point redemptions and streams automatically while tracking is on.
          </Typography>
          <Typography sx={{ mb: 1.5, fontSize: "13px", color: "text.secondary", lineHeight: 1.6 }}>
            If you don't sign in or open this dashboard on Fwitz for <strong>90 days</strong>, tracking pauses
            automatically. Streaming on Twitch doesn't count as activity. Only visiting Fwitz does.
          </Typography>
          <Typography sx={{ fontSize: "13px", color: "text.secondary", lineHeight: 1.6 }}>
            Coming back turns tracking on again. You can also turn it on or off yourself with the
            switch at the top of the dashboard.
          </Typography>
        </DialogContent>
        <Divider sx={{ borderColor: "rgba(255,255,255,0.1)" }} />
        <DialogActions sx={{ px: 3, py: 2 }}>
          <Button
            onClick={() => setTrackingNoticeOpen(false)}
            variant="contained"
          >
            Got it
          </Button>
        </DialogActions>
      </Dialog>

      {/* Confirm streak reward dialog */}
      <Dialog
        open={confirmDialogOpen}
        onClose={cancelStreakReward}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle sx={{ pb: 1 }}>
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
          <Typography sx={{ mb: 2, fontSize: "13px", color: "text.secondary", lineHeight: 1.6 }}>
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
            variant="outlined"
          >
            Cancel
          </Button>
          <Button
            onClick={confirmStreakReward}
            disabled={streakRewardSaving}
            variant="contained"
          >
            {streakRewardSaving ? "Saving..." : "Confirm"}
          </Button>
        </DialogActions>
      </Dialog>
    </main>
  );
}
