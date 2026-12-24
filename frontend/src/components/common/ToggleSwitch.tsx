import React from "react";

export interface ToggleSwitchProps {
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
  label?: string;
  ariaLabel?: string;
}

/**
 * Accessible switch control replacing awkward text state buttons.
 */
export const ToggleSwitch: React.FC<ToggleSwitchProps> = ({
  checked,
  onChange,
  disabled = false,
  label,
  ariaLabel,
}) => {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel || label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="inline-flex items-center gap-2 text-[12px] font-semibold disabled:opacity-50 cursor-pointer select-none"
    >
      <span
        className={`cv-switch-track relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors ${
          checked
            ? "border-[var(--cv-accent)] bg-[var(--cv-accent)]"
            : "border-[var(--cv-rule-strong)] bg-[var(--cv-surface-sunken)]"
        }`}
      >
        <span
          className={`cv-switch-knob inline-block h-3.5 w-3.5 rounded-full border border-transparent transition-transform ${
            checked
              ? "translate-x-4 bg-[var(--cv-accent-ink)]"
              : "translate-x-0.5 bg-[var(--cv-ink-muted)]"
          }`}
        />
      </span>
      {label && (
        <span className={checked ? "text-[var(--cv-ink)]" : "text-[var(--cv-ink-muted)]"}>
          {label}
        </span>
      )}
    </button>
  );
};
