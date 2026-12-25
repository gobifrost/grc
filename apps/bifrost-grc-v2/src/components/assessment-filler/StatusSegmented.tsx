import type { ControlStatus } from "../../lib/types";

interface StatusSegmentedProps {
  value: ControlStatus | undefined | null;
  onChange: (next: ControlStatus) => void;
  disabled?: boolean;
  fullWidth?: boolean;
}

const OPTIONS: Array<{ value: ControlStatus; label: string }> = [
  { value: "compliant", label: "Compliant" },
  { value: "partially_compliant", label: "Partial" },
  { value: "non_compliant", label: "Non-comp." },
  { value: "not_assessed", label: "Unrated" },
  { value: "not_applicable", label: "N/A" },
];

export default function StatusSegmented({ value, onChange, disabled, fullWidth = false }: StatusSegmentedProps) {
  return (
    <>
      <select
        aria-label="Control status"
        className="cv-status-select"
        value={value ?? "not_assessed"}
        disabled={disabled}
        onChange={e => onChange(e.target.value as ControlStatus)}
      >
        {OPTIONS.map(option => (
          <option key={option.value} value={option.value}>
            {option.value.charAt(0).toUpperCase() + option.value.slice(1).replace(/_/g, " ")}
          </option>
        ))}
      </select>
      <div
        className={"cv-status-options cv-segmented cv-segmented--equal" + (fullWidth ? " cv-segmented--full" : "")}
        role="radiogroup"
        aria-label="Control status"
      >
        {OPTIONS.map((opt) => {
          const active = (value ?? "not_assessed") === opt.value;
          return (
            <button
              key={opt.value}
              type="button"
              role="radio"
              aria-checked={active}
              aria-label={opt.value.replace(/_/g, " ")}
              disabled={disabled}
              className={"cv-segmented__btn " + (active ? "cv-segmented__btn--active" : "")}
              onClick={(e) => {
                e.stopPropagation();
                if (!active) onChange(opt.value);
              }}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
    </>
  );
}
