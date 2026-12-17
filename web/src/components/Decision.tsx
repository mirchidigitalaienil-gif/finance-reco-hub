import { Check, Wrench } from "lucide-react";

import { cn } from "./ui";

const options = [
  { value: "Accepted", icon: Check, hint: "The difference is explained", on: "border-emerald-500 bg-emerald-50 ring-1 ring-emerald-500", iconOn: "text-emerald-600" },
  { value: "Needs fix", icon: Wrench, hint: "A source must be corrected", on: "border-amber-500 bg-amber-50 ring-1 ring-amber-500", iconOn: "text-amber-600" },
];

/** The two review decisions as large toggle cards; clicking the chosen one again clears it. */
export function DecisionPicker({ value, onChange, disabled, compact }: {
  value: string | null;
  onChange: (value: string | null) => void;
  disabled?: boolean;
  compact?: boolean;
}) {
  return (
    <div className={cn("grid grid-cols-1 gap-2", !compact && "sm:grid-cols-2")} role="radiogroup" aria-label="Decision">
      {options.map(({ value: option, icon: Icon, hint, on, iconOn }) => {
        const selected = value === option;
        return (
          <button
            key={option}
            type="button"
            role="radio"
            aria-checked={selected}
            disabled={disabled}
            onClick={() => onChange(selected ? null : option)}
            className={cn(
              "flex items-start gap-2.5 rounded-lg border p-3 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-60",
              selected ? on : "border-slate-200 hover:border-slate-300 hover:bg-slate-50",
            )}
          >
            <Icon size={16} className={cn("mt-0.5 shrink-0", selected ? iconOn : "text-slate-400")} />
            <span>
              <span className="block text-sm font-medium">{option}</span>
              <span className="block text-xs text-slate-500">{hint}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
