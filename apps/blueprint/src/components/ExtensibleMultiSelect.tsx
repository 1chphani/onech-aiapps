import { useId, useState } from "react";
import { Plus, X } from "lucide-react";
import {
  addCustomMultiSelectValue,
  toggleMultiSelectValue,
} from "../lib/readiness";

export interface MultiSelectOption {
  value: string;
  label: string;
}

interface ExtensibleMultiSelectProps {
  label: string;
  description?: string;
  options: readonly MultiSelectOption[];
  selected: string[];
  onChange: (nextValues: string[]) => void;
  addPlaceholder?: string;
  validationPattern?: RegExp;
  validationHint?: string;
}

export function ExtensibleMultiSelect({
  label,
  description,
  options,
  selected,
  onChange,
  addPlaceholder = "+ Add other…",
  validationPattern,
  validationHint,
}: ExtensibleMultiSelectProps) {
  const inputId = useId();
  const [customValue, setCustomValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  const presetValues = new Set(options.map((opt) => opt.value));
  const customSelected = selected.filter((val) => !presetValues.has(val));

  function handleAdd() {
    const result = addCustomMultiSelectValue(
      selected,
      customValue,
      validationPattern,
      validationHint,
    );
    if (!result.added) {
      setError(result.error);
      return;
    }
    setError(null);
    setCustomValue("");
    onChange(result.nextValues);
  }

  return (
    <fieldset className="space-y-2 border-0 p-0 m-0">
      <legend className="text-sm font-semibold">{label}</legend>
      {description ? <p className="text-xs bp-muted">{description}</p> : null}

      <div className="flex flex-wrap gap-2" role="group" aria-label={label}>
        {options.map((option) => {
          const isSelected = selected.includes(option.value);
          return (
            <button
              key={option.value}
              type="button"
              aria-pressed={isSelected}
              onClick={() => onChange(toggleMultiSelectValue(selected, option.value))}
              className="sh-chip px-3 py-1.5 text-xs inline-flex items-center gap-1.5"
            >
              <span>{option.label}</span>
            </button>
          );
        })}

        {customSelected.map((custom) => (
          <button
            key={custom}
            type="button"
            aria-pressed="true"
            aria-label={`Remove ${custom}`}
            onClick={() => onChange(toggleMultiSelectValue(selected, custom))}
            className="sh-chip px-3 py-1.5 text-xs inline-flex items-center gap-1.5 bp-mono"
          >
            <span>{custom}</span>
            <X size={13} strokeWidth={1.5} aria-hidden="true" />
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2 pt-1">
        <label htmlFor={inputId} className="sr-only">
          Add custom value for {label}
        </label>
        <input
          id={inputId}
          type="text"
          value={customValue}
          onChange={(event) => {
            setCustomValue(event.target.value);
            if (error) setError(null);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              handleAdd();
            }
          }}
          placeholder={addPlaceholder}
          aria-invalid={error ? "true" : "false"}
          className="sh-input max-w-xs"
        />
        <button
          type="button"
          onClick={handleAdd}
          className="sh-btn-outline px-3 py-2 text-xs inline-flex items-center gap-1.5"
        >
          <Plus size={14} strokeWidth={1.5} aria-hidden="true" />
          <span>Add</span>
        </button>
      </div>

      {error ? (
        <p className="text-xs" style={{ color: "var(--ds-rose-fg)" }} role="alert">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
