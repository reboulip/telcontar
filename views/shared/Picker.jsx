import { useState } from "preact/hooks";

// The list only holds the choice: the button sends it. An arrow key changes a closed list at
// once, so acting on the change would act on every option a keyboard user passes by.
export function Picker({ label, testid, placeholder, action, options, disabled, onPick }) {
  const [value, setValue] = useState("");
  return (
    <span class="picker">
      <select
        aria-label={label}
        data-testid={testid}
        disabled={disabled}
        value={value}
        onChange={(event) => setValue(event.currentTarget.value)}
      >
        <option value="" disabled>
          {placeholder}
        </option>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      <button
        type="button"
        data-testid={`${testid}-go`}
        aria-label={`${action}: ${label}`}
        disabled={disabled || !value}
        onClick={() => {
          setValue("");
          onPick(value);
        }}
      >
        {action}
      </button>
    </span>
  );
}
