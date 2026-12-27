import { useId } from "react";
import type { PageField } from "./api";

interface Props {
  field: PageField;
  value: string;
  onChange: (value: string) => void;
}

export function FieldInput({ field, value, onChange }: Props) {
  const id = useId();
  const common = {
    id,
    value,
    "aria-describedby": field.hint ? `${id}-hint` : undefined,
    onChange: (event: { target: { value: string } }) => onChange(event.target.value),
  };

  return (
    <div className="form-row">
      <label htmlFor={id}>{field.label}</label>
      {field.kind === "choice" ? (
        <select className="input" {...common}>
          {field.options.map((option) => (
            <option key={option}>{option}</option>
          ))}
        </select>
      ) : field.kind === "number" ? (
        <span className="input input-units">
          {field.prefix && <span>{field.prefix}</span>}
          <input inputMode="decimal" autoComplete="off" {...common} />
          {field.suffix && <span>{field.suffix}</span>}
        </span>
      ) : (
        <input className="input" type={field.kind === "day" ? "date" : "text"} {...common} />
      )}
      {field.hint && (
        <p id={`${id}-hint`} className="hint">
          {field.hint}
        </p>
      )}
    </div>
  );
}
