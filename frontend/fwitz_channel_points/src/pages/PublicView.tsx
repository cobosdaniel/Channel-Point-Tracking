import { useStreamStatus } from "../lib/useStreamStatus";
import { useEffect, useState } from "react";
import QuickDateFilter from "../components/QuickDateFilter";
import StreakRules from "../components/StreakRules";
import { ALL_TIME } from "../lib/dateFilter";
import type { DateFilterState } from "../lib/dateFilter";
import { useParams } from "react-router-dom";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import Paper from "@mui/material/Paper";
import Divider from "@mui/material/Divider";
import RewardDropdown from "../components/RewardDropdown";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemText from "@mui/material/ListItemText";
import CircularProgress from "@mui/material/CircularProgress";
import Alert from "@mui/material/Alert";

const API_BASE = import.meta.env.VITE_API_URL;

const medalColors: Record<number, string> = { 1: "#ffda77", 2: "#d1d1ee", 3: "#ecac89" };
const medalLabel:  Record<number, string> = { 1: "1st",     2: "2nd",     3: "3rd"     };

type Reward = {
  id:    string;
  title: string;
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

type StreakEntry = {
  user_name:      string;
  streak:         number;
  longest_streak: number;
  updated_at:     string | null;
};

type TrackerEntry = {
  user_name: string;
  count:     number;
};

function SectionCard({
  title,
  action,
  children,
}: {
  title: string;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <Paper component="section" className="site-card public-card" elevation={0}>
      <Box className="card-heading">
        <Typography component="h2" variant="h6">{title}</Typography>
        {action && <Box className="public-controls">{action}</Box>}
      </Box>
      <Divider />
      <Box sx={{ pt: 1 }}>{children}</Box>
    </Paper>
  );
}

function EmptyState({ message }: { message: string }) {
  return (
    <Typography sx={{ color: "text.secondary", fontSize: "13px", py: 1 }}>{message}</Typography>
  );
}

export default function PublicView() {
  const { login } = useParams<{ login: string }>();

  const { status, loading, notFound } = useStreamStatus(login);
  const error = notFound ? `No tracker found for "${login}".` : "";

  const [pointsEntries, setPointsEntries] = useState<PointsEntry[]>([]);
  const [pointsLoading, setPointsLoading] = useState(false);
  const [pointsFilter,  setPointsFilter]  = useState<DateFilterState>(ALL_TIME);

  const [rewards,         setRewards]         = useState<Reward[]>([]);
  const [selectedReward,  setSelectedReward]  = useState("");
  const [trackerEntries,  setTrackerEntries]  = useState<TrackerEntry[]>([]);
  const [trackerLoading,  setTrackerLoading]  = useState(false);
  const [trackerFilter,   setTrackerFilter]   = useState<DateFilterState>(ALL_TIME);

  const [streaks,        setStreaks]        = useState<StreakEntry[]>([]);
  const [streaksLoading, setStreaksLoading] = useState(false);

  // ── Leaderboard fetch ───────────────────────────────────────────────────────
  useEffect(() => {
    if (!login || loading || error) return;
    let cancelled = false;
    setPointsLoading(true);
    const params = new URLSearchParams();
    if (pointsFilter.from) params.set("from_date", pointsFilter.from);
    if (pointsFilter.to)   params.set("to_date",   pointsFilter.to);
    fetch(`${API_BASE}/api/public/${login}/points-leaderboard?${params}`)
      .then((r) => r.ok ? r.json() : [])
      .then((data) => { if (!cancelled) setPointsEntries(data); })
      .catch(console.error)
      .finally(() => { if (!cancelled) setPointsLoading(false); });
    return () => { cancelled = true; };
  }, [login, loading, error, pointsFilter.from, pointsFilter.to]);

  // ── Redemption Tracker: reward list ─────────────────────────────────────────
  useEffect(() => {
    if (!login || loading || error) return;
    fetch(`${API_BASE}/api/public/${login}/rewards`)
      .then((r) => r.ok ? r.json() : [])
      .then((data: Reward[]) => {
        setRewards(data);
        setSelectedReward((prev) =>
          prev && data.some((r) => r.id === prev) ? prev : (data[0]?.id ?? "")
        );
      })
      .catch(console.error);
  }, [login, loading, error]);

  // ── Redemption Tracker: leaderboard for selected reward ─────────────────────
  useEffect(() => {
    if (!login || loading || error || !selectedReward) {
      setTrackerEntries([]);
      return;
    }
    let cancelled = false;
    setTrackerLoading(true);
    const params = new URLSearchParams({ reward_id: selectedReward });
    if (trackerFilter.from) params.set("from_date", trackerFilter.from);
    if (trackerFilter.to)   params.set("to_date",   trackerFilter.to);
    fetch(`${API_BASE}/api/public/${login}/leaderboard?${params}`)
      .then((r) => r.ok ? r.json() : [])
      .then((data) => { if (!cancelled) setTrackerEntries(data); })
      .catch(console.error)
      .finally(() => { if (!cancelled) setTrackerLoading(false); });
    return () => { cancelled = true; };
  }, [login, loading, error, selectedReward, trackerFilter.from, trackerFilter.to]);

  // ── Streaks fetch — no date filter, streaks are a running total ─────────────
  useEffect(() => {
    if (!login || loading || error) return;
    setStreaksLoading(true);
    fetch(`${API_BASE}/api/public/${login}/streaks`)
      .then((r) => r.ok ? r.json() : [])
      .then(setStreaks)
      .catch(console.error)
      .finally(() => setStreaksLoading(false));
  }, [login, loading, error]);

  if (loading) {
    return (
      <Box sx={{ display: "flex", alignItems: "center", justifyContent: "center", minHeight: "60vh" }}>
        <CircularProgress sx={{ color: "primary.main" }} />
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

  return (
    <Box component="main" sx={{ maxWidth: "800px", mx: "auto", px: { xs: 1.75, sm: 3 }, pt: 3 }}>
      <div className="public-heading">
        <h1 className="hero-title">{login}</h1>
        <span role="status" className={status.live ? "channel-status online" : "channel-status"}>
          {status.live === true ? "LIVE" : status.live === false ? "OFFLINE" : "Status unavailable"}
        </span>
      </div>

      <Stack spacing={2}>
        <SectionCard
          title="Leaderboard"
          action={<QuickDateFilter value={pointsFilter} onChange={setPointsFilter} />}
        >
          {pointsLoading ? (
            <Box sx={{ display: "flex", justifyContent: "center", py: 2 }}>
              <CircularProgress size={24} sx={{ color: "primary.main" }} />
            </Box>
          ) : pointsEntries.length === 0 ? (
            <EmptyState message="No points earned yet." />
          ) : (
            <List disablePadding>
              {pointsEntries.map((entry, i) => {
                const rank  = i + 1;
                const color = medalColors[rank] ?? "primary.main";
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
                        primary: { sx: { fontSize: "14px", fontWeight: 600, color: "text.primary", overflowWrap: "anywhere" } },
                      }}
                    />
                    <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
                      <Typography sx={{ fontSize: "12px", color: "text.secondary", display: "flex", flexWrap: "wrap", gap: 1 }}>
                        {entry.count_1st     > 0 && <span><span role="img" aria-label="1st place">🥇</span>×{entry.count_1st}</span>}
                        {entry.count_2nd     > 0 && <span><span role="img" aria-label="2nd place">🥈</span>×{entry.count_2nd}</span>}
                        {entry.count_3rd     > 0 && <span><span role="img" aria-label="3rd place">🥉</span>×{entry.count_3rd}</span>}
                        {entry.count_lurker  > 0 && <span><span role="img" aria-label="Lurker redemptions">👀</span>×{entry.count_lurker}</span>}
                        {entry.count_checkin > 0 && <span><span role="img" aria-label="Check-ins">✓</span>×{entry.count_checkin}</span>}
                      </Typography>
                      <Typography sx={{ fontSize: "14px", fontWeight: 700, color, whiteSpace: "nowrap" }}>
                        {entry.total_points}pts
                      </Typography>
                    </Stack>
                  </ListItem>
                );
              })}
            </List>
          )}
        </SectionCard>

        <SectionCard
          title="Redemption Tracker"
          action={
            rewards.length > 0 ? (
              <>
                <RewardDropdown value={selectedReward} options={rewards} onChange={setSelectedReward} />
                <QuickDateFilter value={trackerFilter} onChange={setTrackerFilter} />
              </>
            ) : undefined
          }
        >
          {rewards.length === 0 ? (
            <EmptyState message="No redemptions tracked yet." />
          ) : trackerLoading ? (
            <Box sx={{ display: "flex", justifyContent: "center", py: 2 }}>
              <CircularProgress size={24} sx={{ color: "primary.main" }} />
            </Box>
          ) : trackerEntries.length === 0 ? (
            <EmptyState message="No redemptions yet for this reward." />
          ) : (
            <List disablePadding>
              {trackerEntries.map((entry, i) => {
                const rank  = i + 1;
                const color = medalColors[rank] ?? "primary.main";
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
                        primary: { sx: { fontSize: "14px", fontWeight: 600, color: "text.primary", overflowWrap: "anywhere" } },
                      }}
                    />
                    <Typography sx={{ fontSize: "14px", fontWeight: 700, color, whiteSpace: "nowrap" }}>
                      {entry.count}
                    </Typography>
                  </ListItem>
                );
              })}
            </List>
          )}
        </SectionCard>

        <SectionCard title="Watch Streaks">
          <StreakRules />
          {streaksLoading ? (
            <Box sx={{ display: "flex", justifyContent: "center", py: 2 }}>
              <CircularProgress size={24} sx={{ color: "primary.main" }} />
            </Box>
          ) : streaks.length === 0 ? (
            <EmptyState message="No check-ins yet." />
          ) : (
            <List disablePadding>
              {streaks.map((entry, i) => {
                const streakColor =
                  entry.streak >= 20 ? "#ffda77" :
                  entry.streak >= 10 ? "#ff8f8f" :
                  entry.streak >= 5  ? "primary.main" : "text.secondary";
                return (
                  <ListItem
                    key={entry.user_name}
                    disableGutters
                    sx={{ px: 1, py: 0.75, borderRadius: "8px", mb: 0.5 }}
                  >
                    <Typography sx={{ width: 28, fontSize: "12px", color: "text.secondary", flexShrink: 0 }}>
                      #{i + 1}
                    </Typography>
                    <ListItemText
                      primary={entry.user_name}
                      slotProps={{
                        primary: { sx: { fontSize: "14px", fontWeight: 600, color: "text.primary", overflowWrap: "anywhere" } },
                      }}
                    />
                    <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
                      <Typography sx={{ fontSize: "13px", fontWeight: 700, color: streakColor }}>
                        current: {entry.streak}
                      </Typography>
                      <Typography sx={{ fontSize: "12px", color: "text.secondary" }}>
                        best: {entry.longest_streak}
                      </Typography>
                    </Stack>
                  </ListItem>
                );
              })}
            </List>
          )}
        </SectionCard>
      </Stack>
    </Box>
  );
}
