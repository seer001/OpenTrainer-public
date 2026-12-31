import { Button } from "./Button";
import { DEFAULT_RANGE_PRESETS, resolvePreset, type DateRange, type RangePreset } from "../../utils/dateRange";

export function DateRangePicker({
  value,
  onChange,
  max,
  presets = DEFAULT_RANGE_PRESETS,
  label = "日期區間",
}: {
  value: DateRange;
  onChange: (next: DateRange) => void;
  /** Latest selectable date; usually the local "today". */
  max: string;
  presets?: readonly RangePreset[];
  label?: string;
}) {
  const invalid = value.from > value.to;

  return (
    <div className="date-range" role="group" aria-label={label}>
      <label>
        起
        <input
          type="date"
          aria-label="起始日期"
          value={value.from}
          max={max}
          onChange={(event) => onChange({ ...value, from: event.target.value })}
        />
      </label>
      <label>
        訖
        <input
          type="date"
          aria-label="結束日期"
          value={value.to}
          max={max}
          onChange={(event) => onChange({ ...value, to: event.target.value })}
        />
      </label>
      <div className="date-range-presets">
        {presets.map((preset) => (
          <Button key={preset.id} variant="ghost" onClick={() => onChange(resolvePreset(preset, max))}>
            {preset.label}
          </Button>
        ))}
      </div>
      {invalid && (
        <p className="date-range-error" role="alert">
          起始日期不可晚於結束日期，區間未套用。
        </p>
      )}
    </div>
  );
}
