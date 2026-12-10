export type QuickMode = "month" | "year" | "all" | "custom";
export type DateFilterState = { mode: QuickMode; from: string; to: string };
export const ALL_TIME: DateFilterState = { mode: "all", from: "", to: "" };

export function toISODate(date: Date): string {
  return `${String(date.getFullYear()).padStart(4, "0")}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

export function calendarMonth(month: string, offset = 0): DateFilterState {
  const [year, number] = month.split("-").map(Number);
  const start = new Date(0);
  start.setFullYear(year, number - 1 + offset, 1);
  start.setHours(0, 0, 0, 0);
  const end = new Date(start);
  end.setMonth(end.getMonth() + 1, 0);
  return { mode: "custom", from: toISODate(start), to: toISODate(end) };
}

export function selectDateMode(mode: QuickMode, value: DateFilterState, now = new Date()): DateFilterState {
  if (mode === "all") return ALL_TIME;
  if (mode === "custom") return { ...value, mode };
  const start = new Date(now);
  start.setDate(1);
  if (mode === "year") start.setMonth(0);
  return { mode, from: toISODate(start), to: toISODate(now) };
}
