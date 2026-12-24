import { useEffect, useState } from "react";

interface Props {
  value: number;
  onCommit: (n: number) => void;
  label: string;
  min?: number;
  max?: number;
  step?: number;
}

/** A number input that lets you clear it while typing and only commits valid numbers. */
export function NumberField({ value, onCommit, label, min = 0, max, step = 1 }: Props) {
  const [text, setText] = useState(String(value));

  useEffect(() => {
    setText((current) => (Number(current) === value ? current : String(value)));
  }, [value]);

  return (
    <input
      type="number"
      aria-label={label}
      value={text}
      min={min}
      max={max}
      step={step}
      onChange={(e) => {
        setText(e.target.value);
        const n = Number(e.target.value);
        if (e.target.value.trim() !== "" && Number.isFinite(n) && n >= min && (max === undefined || n <= max)) {
          onCommit(n);
        }
      }}
    />
  );
}
