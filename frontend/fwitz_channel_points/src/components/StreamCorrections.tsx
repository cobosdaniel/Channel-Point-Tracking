import { useState } from "react";
import type { FormEvent } from "react";
import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import type { SxProps, Theme } from "@mui/material/styles";
import { apiFetch } from "../lib/apiFetch";

const correctionPath = "/api/stream-corrections";
const reportLabels = {
  missed_stream: "Stream wasn't recorded",
  streak_error: "Watch streak was miscalculated",
};
type ReportKind = keyof typeof reportLabels;

type Report = {
  id: number;
  kind: ReportKind;
  stream_started_at: string;
  details: string;
  status: "pending" | "approved" | "rejected";
  review_note: string | null;
};

const statusLabels = { pending: "Pending review", approved: "Approved", rejected: "Rejected" };

export default function StreamCorrections({ paperSx }: { paperSx: SxProps<Theme> }) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<ReportKind>("missed_stream");
  const [startedAt, setStartedAt] = useState("");
  const [details, setDetails] = useState("");
  const [reports, setReports] = useState<Report[]>([]);
  const [loading, setLoading] = useState(false);
  const [historyError, setHistoryError] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState<number | null>(null);
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  async function loadReports() {
    setLoading(true);
    setHistoryError(false);
    try {
      const response = await apiFetch(correctionPath);
      if (!response.ok) throw new Error("Could not load requests.");
      setReports(await response.json());
    } catch {
      setHistoryError(true);
    } finally {
      setLoading(false);
    }
  }

  function openForm() {
    setOpen(true);
    setError("");
    setReceipt(null);
    void loadReports();
  }

  async function submitReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setError("");
    setReceipt(null);
    const streamStart = new Date(startedAt);
    if (Number.isNaN(streamStart.getTime()) || streamStart.getTime() > Date.now()) {
      setError("Enter a stream start time in the past.");
      return;
    }
    if (!details.trim()) {
      setError("Describe what happened and what should be corrected.");
      return;
    }

    setSubmitting(true);
    try {
      const response = await apiFetch(correctionPath, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind, stream_started_at: streamStart.toISOString(), details: details.trim() }),
      });
      if (response.status === 429) {
        setError("Too many requests. Wait a minute and try again.");
        return;
      }
      if (!response.ok) throw new Error("Could not submit request.");
      const result: { id: number } = await response.json();
      setReceipt(result.id);
      setStartedAt("");
      setDetails("");
      await loadReports();
    } catch {
      setError("Could not submit your request. Try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      <Button size="small" onClick={openForm} sx={{ mt: 1, color: "#c5bcff" }}>
        Request a correction
      </Button>
      <Dialog
        open={open}
        onClose={() => { if (!submitting) setOpen(false); }}
        aria-labelledby="stream-correction-title"
        slotProps={{ paper: { sx: paperSx } }}
        fullWidth
        maxWidth="sm"
      >
        <DialogTitle id="stream-correction-title">Request a stream correction</DialogTitle>
        <DialogContent>
          <Stack component="form" id="stream-correction-form" onSubmit={submitReport} spacing={2} sx={{ pt: 1 }}>
            <TextField
              label="Issue"
              select
              value={kind}
              onChange={(event) => setKind(event.target.value as ReportKind)}
              disabled={submitting}
            >
              {Object.entries(reportLabels).map(([value, label]) => (
                <MenuItem key={value} value={value}>{label}</MenuItem>
              ))}
            </TextField>
            <TextField
              label="Stream start"
              type="datetime-local"
              value={startedAt}
              onChange={(event) => setStartedAt(event.target.value)}
              helperText={`Times are in ${timezone}.`}
              slotProps={{ inputLabel: { shrink: true } }}
              disabled={submitting}
              required
            />
            <TextField
              label="What happened?"
              value={details}
              onChange={(event) => setDetails(event.target.value)}
              helperText="Include any disconnect or restart times, affected Twitch usernames, and a VOD link if available."
              slotProps={{ htmlInput: { maxLength: 2000 } }}
              disabled={submitting}
              multiline
              minRows={3}
              required
            />
            {error && <Alert severity="error">{error}</Alert>}
            {receipt !== null && <Alert severity="success">Request #{receipt} was submitted for review.</Alert>}
          </Stack>
          <Stack component="section" aria-label="Recent correction requests" spacing={1.5} sx={{ mt: 3 }}>
            <Typography variant="subtitle1">Recent requests</Typography>
            {loading && <Typography role="status" variant="body2">Loading requests…</Typography>}
            {historyError && (
              <Alert severity="error" action={<Button onClick={() => void loadReports()}>Retry</Button>}>
                Could not load recent requests.
              </Alert>
            )}
            {!loading && !historyError && reports.length === 0 && (
              <Typography variant="body2">No requests yet.</Typography>
            )}
            {reports.map((report) => (
              <Stack key={report.id} spacing={0.5} sx={{ overflowWrap: "anywhere" }}>
                <Divider />
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  #{report.id} · {reportLabels[report.kind]} · {statusLabels[report.status]}
                </Typography>
                <Typography variant="body2">{new Date(report.stream_started_at).toLocaleString()}</Typography>
                <Typography variant="body2" sx={{ whiteSpace: "pre-wrap" }}>{report.details}</Typography>
                {report.review_note && <Typography variant="body2">{report.review_note}</Typography>}
              </Stack>
            ))}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button disabled={submitting} onClick={() => setOpen(false)}>Close</Button>
          <Button disabled={submitting} type="submit" form="stream-correction-form" variant="contained">
            {submitting ? "Submitting…" : "Submit for review"}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
