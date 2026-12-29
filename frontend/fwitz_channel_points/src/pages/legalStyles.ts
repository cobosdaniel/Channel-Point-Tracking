const body = { color: "var(--muted)", fontSize: 15, marginBottom: 12 };
const inset = {
  border: "1px solid var(--line)", borderRadius: "var(--control-radius)",
  background: "rgba(255,255,255,.04)", padding: "14px 16px",
};

export const legalStyles = {
  wrap: {
    maxWidth: 760, padding: "var(--card-padding)",
    background: "var(--card)", border: "1px solid var(--card-border)", borderRadius: "var(--card-radius)",
    boxShadow: "var(--card-shadow)", lineHeight: 1.65, overflowWrap: "anywhere",
  },
  h1: { fontSize: "clamp(24px, 4vw, 32px)", margin: "0 0 4px", lineHeight: 1.2, fontWeight: 800 },
  meta: { color: "var(--muted)", fontSize: 13, marginBottom: 22 },
  notice: { ...inset, color: "var(--text)", fontSize: 14, marginBottom: 28 },
  h2: { fontSize: 18, fontWeight: 800, margin: "30px 0 8px" },
  h3: { fontSize: 16, fontWeight: 700, margin: "18px 0 8px" },
  p: body,
  ul: { ...body, paddingLeft: 20 },
  callout: { ...body, ...inset, margin: "12px 0" },
  a: { color: "var(--accent)", textDecoration: "underline", textUnderlineOffset: 3 },
} as const;
