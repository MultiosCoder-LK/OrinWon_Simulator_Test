import { Eye, EyeOff } from "lucide-react";
import { useState } from "react";
import { explain, post } from "../api";
import { usePay } from "./context";
import { Field } from "./Parts";

/** Full Social Security numbers, only fetched while an admin wants to see them. */
export function useNumbers(employees: number[]) {
  const { path } = usePay();
  const [found, setFound] = useState<Record<number, string> | null>(null);
  const [error, setError] = useState("");
  return {
    error,
    shown: found !== null,
    /** The full number if it is shown and is the same one, or else the masked one. */
    of: (id: number, masked: string) => (found?.[id]?.slice(-4) === masked.slice(-4) ? found[id]! : masked),
    hide: () => setFound(null),
    show: async () => {
      setError("");
      try {
        const answer = await post<Record<number, string>>(`${path}/numbers`, { employees });
        if (Object.keys(answer).length > 0) setFound(answer);
        else setError("No full number is on file. Enter it in Populus, under Personal.");
      } catch (problem) {
        setError(explain(problem));
      }
    },
  };
}

type Numbers = ReturnType<typeof useNumbers>;

export function NumbersButton({ numbers, many = false, className }: { numbers: Numbers; many?: boolean; className?: string }) {
  const Icon = numbers.shown ? EyeOff : Eye;
  return (
    <>
      <button data-writes
        type="button"
        className={className ?? "button button-quiet with-icon"}
        onClick={() => (numbers.shown ? numbers.hide() : void numbers.show())}
      >
        <Icon size={18} aria-hidden />
        {numbers.shown ? "Mask" : "Show full"} number{many ? "s" : ""}
      </button>
      {numbers.error && (
        <span className="error" role="alert">
          {numbers.error}
        </span>
      )}
    </>
  );
}

/** Someone's number on their page: masked, with buttons to show it and to enter another. */
export function NumberField({
  employee,
  typed,
  onChange,
}: {
  employee?: { id: number; ssn_last4: string; has_ssn: boolean };
  typed: string | null;
  onChange: (typed: string | null) => void;
}) {
  const numbers = useNumbers(employee ? [employee.id] : []);
  if (!employee?.ssn_last4 || typed !== null)
    return (
      <Field
        label="Social Security number"
        inputMode="numeric"
        maxLength={11}
        autoComplete="off"
        placeholder="123-45-6789"
        hint={
          employee?.ssn_last4
            ? "Leave it empty to keep the one on file."
            : "Stored encrypted, and masked until an admin shows it. The last four digits alone are fine too."
        }
        value={typed ?? ""}
        onChange={onChange}
      />
    );
  return (
    <div className="form-row" role="group" aria-label="Social Security number">
      <span className="ssn-label">Social Security number</span>
      <span className="ssn-number">{numbers.of(employee.id, `XXX-XX-${employee.ssn_last4}`)}</span>
      <div className="ssn-actions">
        {employee.has_ssn && <NumbersButton numbers={numbers} className="text-button with-icon" />}
        <button
          type="button"
          className="text-button"
          onClick={() => {
            numbers.hide();
            onChange("");
          }}
        >
          {employee.has_ssn ? "Change" : "Enter the full number"}
        </button>
      </div>
    </div>
  );
}
