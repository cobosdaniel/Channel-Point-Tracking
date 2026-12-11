import { useState } from "react";
import type { FormEvent } from "react";
import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControlLabel from "@mui/material/FormControlLabel";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import type { SxProps, Theme } from "@mui/material/styles";
import { apiFetch } from "../lib/apiFetch";

const settingsPath = "/api/streak-recovery";
const defaultCost = 1000;

type Settings = {
  authorized: boolean;
  reward_id: string | null;
  cost: number | null;
  enabled: boolean;
  recovery_days: number;
};

async function readSettings(response: Response): Promise<Settings> {
  if (response.ok) return response.json();
  const error = await response.json().catch(() => ({}));
  throw new Error(typeof error.detail === "string" ? error.detail : "Twitch reward settings are unavailable.");
}

export default function StreakRecovery({ paperSx }: { paperSx: SxProps<Theme> }) {
  const [open, setOpen] = useState(false);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [cost, setCost] = useState(String(defaultCost));
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  function applySettings(next: Settings) {
    setSettings(next);
    setCost(String(next.cost ?? defaultCost));
    setEnabled(next.enabled);
  }

  async function openSettings() {
    setOpen(true);
    setBusy(true);
    setSettings(null);
    setError("");
    setNotice("");
    try {
      applySettings(await readSettings(await apiFetch(settingsPath)));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not load settings.");
    } finally {
      setBusy(false);
    }
  }

  async function saveSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setNotice("");
    setError("");
    try {
      const response = await apiFetch(settingsPath, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cost: Number(cost), enabled }),
      });
      applySettings(await readSettings(response));
      setNotice("Twitch reward settings saved.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save settings.");
    } finally {
      setBusy(false);
    }
  }

  async function reconnect() {
    setBusy(true);
    setError("");
    try {
      const response = await apiFetch("/auth/twitch/login-url");
      if (!response.ok) throw new Error("Could not open Twitch sign-in.");
      const { auth_url } = await response.json();
      window.location.assign(auth_url);
    } catch {
      setError("Could not open Twitch sign-in. Try again.");
      setBusy(false);
    }
  }

  return (
    <>
      <Button size="small" onClick={() => void openSettings()} sx={{ mt: 1, color: "#c5bcff" }}>
        Streak restoration
      </Button>
      <Dialog
        open={open}
        onClose={() => { if (!busy) setOpen(false); }}
        aria-labelledby="streak-recovery-title"
        slotProps={{ paper: { sx: paperSx } }}
        fullWidth
        maxWidth="xs"
      >
        <DialogTitle id="streak-recovery-title">Streak restoration</DialogTitle>
        <DialogContent>
          <Stack component="form" id="streak-recovery-form" onSubmit={saveSettings} spacing={2} sx={{ pt: 1 }}>
            <Typography variant="body2">
              Free recovery is automatic when a viewer checks in at the next scheduled broadcast within seven days of the original loss. A lost streak of 8 becomes 9. Missing that next scheduled broadcast closes the free option.
            </Typography>
            {busy && !settings && <Typography role="status">Loading Twitch reward settings…</Typography>}
            {settings && !settings.authorized && (
              <>
                <Typography variant="body2">Reconnect Twitch to create a Channel Points reward and refund ineligible requests.</Typography>
                <Button onClick={() => void reconnect()} disabled={busy} variant="outlined">Reconnect Twitch</Button>
              </>
            )}
            {settings?.authorized && (
              <>
                <Typography variant="body2">
                  Viewers can use Twitch Channel Points while you are live or offline within {settings.recovery_days} days of the original loss. A lost streak of 8 returns to 8. Free recovery and Channel Points use the same opportunity, so the same loss cannot be restored twice. Ineligible requests are refunded.
                </Typography>
                <FormControlLabel
                  label="Enable Twitch reward"
                  control={<Switch checked={enabled} disabled={busy} onChange={(event) => setEnabled(event.target.checked)} />}
                />
                <TextField
                  type="number"
                  value={cost}
                  onChange={(event) => setCost(event.target.value)}
                  label="Channel Points cost"
                  slotProps={{ htmlInput: { min: 1, max: 2147483647, step: 1 } }}
                  disabled={busy || (!enabled && !settings.reward_id)}
                  required
                />
              </>
            )}
            {error && <Alert severity="error">{error}</Alert>}
            {notice && <Alert severity="success">{notice}</Alert>}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button disabled={busy} onClick={() => setOpen(false)}>Close</Button>
          {settings?.authorized && (
            <Button
              disabled={busy || (!enabled && !settings.reward_id)}
              type="submit"
              form="streak-recovery-form"
              variant="contained"
            >
              {busy ? "Saving…" : "Save"}
            </Button>
          )}
        </DialogActions>
      </Dialog>
    </>
  );
}
