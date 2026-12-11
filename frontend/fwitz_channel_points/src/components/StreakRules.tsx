import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

export default function StreakRules() {
  return (
    <Box component="details" sx={{ mt: 1.5, color: "#b7a8d0", fontSize: "12px" }}>
      <Box component="summary" sx={{ cursor: "pointer", color: "#c5bcff", py: 0.5 }}>
        How watch streaks work
      </Box>
      <Stack spacing={1} sx={{ pt: 1, "& p": { fontSize: "12px", lineHeight: 1.6 } }}>
        <Typography>
          Each broadcast needs at least 10 minutes of combined live time. Reconnects less than 30 minutes apart belong to the same broadcast; offline time does not count. Each viewer gets one check-in per qualifying broadcast, so two separate broadcasts can both count on the same day.
        </Typography>
        <Typography>
          Missing an actual qualifying scheduled broadcast can break your streak after the 30-minute reconnect window closes. Canceled streams and days when the streamer never goes live carry no penalty. With no schedule configured, every qualifying broadcast is treated as scheduled. Bonus broadcasts add to your streak when you check in, with no penalty for skipping them.
        </Typography>
        <Typography>
          Recover for free by checking in at the next scheduled broadcast within seven days of your original loss. A lost streak of 8 becomes 9. Miss that next scheduled broadcast and the free option closes.
        </Typography>
        <Typography>
          If the streamer enables the recovery reward, you can instead spend Channel Points while they are live or offline within seven days of the original loss. This restores 8 to 8. Either method uses the same recovery opportunity: the same loss cannot be restored twice.
        </Typography>
        <Typography>
          Existing streak totals carry forward. If a broadcast was missed by the tracker or a streak broke incorrectly, the streamer can request a correction.
        </Typography>
      </Stack>
    </Box>
  );
}
