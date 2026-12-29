import { createTheme } from "@mui/material/styles";

// The same palette drives Material controls, portalled dialogs and regular HTML.
export const theme = createTheme({
  palette: {
    mode: "dark",
    primary: { main: "#c5bcff", contrastText: "#17132c" },
    secondary: { main: "#ff7dd1" },
    background: { default: "#0b0a16", paper: "#17132c" },
    text: { primary: "#f4ecff", secondary: "#bcadd7" },
    divider: "rgba(255,255,255,.1)",
  },
  typography: {
    fontFamily: "Inter, Arial, Helvetica, sans-serif",
    button: { textTransform: "none", fontWeight: 600 },
    h6: { fontSize: 18, fontWeight: 800 },
    body2: { fontSize: 13 },
  },
  shape: { borderRadius: 10 },
  components: {
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: {
        root: { minHeight: 34 },
        outlined: { "&.MuiButton-colorPrimary": { borderColor: "var(--control-border)" } },
      },
    },
    MuiButtonBase: {
      styleOverrides: { root: { "&.Mui-focusVisible": { outline: "2px solid #e4dbff", outlineOffset: 2 } } },
    },
    MuiDialog: {
      styleOverrides: { paper: { backgroundImage: "none", border: "1px solid var(--line)",
        "&:not(.MuiDialog-paperFullScreen)": { borderRadius: "var(--card-radius)" } } },
    },
    MuiDialogTitle: { styleOverrides: { root: { fontSize: 18, fontWeight: 800 } } },
    MuiOutlinedInput: {
      styleOverrides: { root: { fontSize: 14 }, notchedOutline: { borderColor: "var(--control-border)" } },
    },
    MuiInputLabel: { styleOverrides: { root: { fontSize: 14 } } },
    MuiAutocomplete: {
      styleOverrides: { paper: { backgroundImage: "none", fontSize: 14, border: "1px solid var(--line)" } },
    },
    MuiSwitch: {
      styleOverrides: { switchBase: { "&.Mui-checked + .MuiSwitch-track": { opacity: 0.75 } } },
    },
  },
});

export const siteVariables = {
  ":root": {
    "--font": theme.typography.fontFamily,
    "--text": theme.palette.text.primary,
    "--muted": theme.palette.text.secondary,
    "--accent": theme.palette.primary.main,
    "--pink": theme.palette.secondary.main,
    "--paper": theme.palette.background.paper,
    "--line": theme.palette.divider,
    "--control-radius": theme.shape.borderRadius + "px",
    "--control-border": "rgba(197,188,255,.28)",
  },
};

export const filterButtonSx = {
  minWidth: 0,
  px: 1.5,
  fontSize: 13,
  "@media (max-width: 359px)": { px: 1 },
};
