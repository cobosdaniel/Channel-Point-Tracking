import Autocomplete from "@mui/material/Autocomplete";
import TextField from "@mui/material/TextField";

type Reward = { id: string; title: string };

export default function RewardDropdown({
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
      getOptionKey={option => option.id}
      getOptionLabel={(option: Reward) => option.title}
      isOptionEqualToValue={(option: Reward, value: Reward) => option.id === value.id}
      sx={{ width: { xs: "100%", sm: 220 }, maxWidth: "100%", minWidth: 0, ".MuiDialog-root &": { width: "100%" } }}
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
