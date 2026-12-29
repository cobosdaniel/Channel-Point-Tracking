import { filterButtonSx } from "../theme";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { calendarMonth, selectDateMode, toISODate } from "../lib/dateFilter";
import type { DateFilterState, QuickMode } from "../lib/dateFilter";

const modes: { mode: QuickMode; label: string }[] = [
  { mode: "month", label: "Month" }, { mode: "year", label: "Year" },
  { mode: "all", label: "All time" }, { mode: "custom", label: "Custom" },
];
const inputSx = { width: 145 };

export default function QuickDateFilter({ value, onChange }: {
  value: DateFilterState;
  onChange: (next: DateFilterState) => void;
}) {
  const month = (value.from || value.to || toISODate(new Date())).slice(0, 7);
  function changeDate(field: "from" | "to", date: string) {
    const next = { ...value, [field]: date };
    // Keep typed ranges valid as well as dates chosen through the native picker.
    if (next.from && next.to && next.from > next.to) {
      next[field === "from" ? "to" : "from"] = date;
    }
    onChange(next);
  }

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5, minWidth: 0 }}>
      <Box role="group" aria-label="Date period" sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
        {modes.map(({ mode, label }) => (
          <Button key={mode} variant={value.mode === mode ? "contained" : "outlined"} aria-pressed={value.mode === mode}
            onClick={() => onChange(selectDateMode(mode, value))}
            sx={filterButtonSx}>
            {label}
          </Button>
        ))}
      </Box>
      {value.mode === "custom" && (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1.5, alignItems: "center" }}>
          <Box sx={{ display: "flex", gap: 0.5, alignItems: "center" }}>
            <Button aria-label="Previous month" size="small" disabled={month <= "0001-01"}
              onClick={() => onChange(calendarMonth(month, -1))} sx={{ minWidth: 30 }}>‹</Button>
            <TextField type="month" label="Jump to month" size="small" value={month}
              onChange={(e) => { if (/^\d{4}-\d{2}$/.test(e.target.value)) onChange(calendarMonth(e.target.value)); }}
              slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: "0001-01", max: "9999-12" } }}
              sx={{ ...inputSx, width: 160 }} />
            <Button aria-label="Next month" size="small" disabled={month >= "9999-12"}
              onClick={() => onChange(calendarMonth(month, 1))} sx={{ minWidth: 30 }}>›</Button>
          </Box>
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
            <TextField type="date" label="From date" size="small" value={value.from}
              onChange={(e) => changeDate("from", e.target.value)}
              slotProps={{ inputLabel: { shrink: true }, htmlInput: { max: value.to || "9999-12-31", min: "0001-01-01" } }} sx={inputSx} />
            <TextField type="date" label="To date" size="small" value={value.to}
              onChange={(e) => changeDate("to", e.target.value)}
              slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: value.from || "0001-01-01", max: "9999-12-31" } }} sx={inputSx} />
          </Box>
        </Box>
      )}
    </Box>
  );
}
