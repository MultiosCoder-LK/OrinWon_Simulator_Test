import { useState } from "react";
import { amount, dollars } from "../ledger/amounts";
import { hours } from "../payroll/Parts";
import type { Part, Sums } from "../payroll/types";
import { PER_YEAR } from "./start";
import type { Result, Typed } from "./types";

type Slice = "net" | "taxes" | "deductions";
const SLICES: Record<Slice, string> = { net: "Take-home pay", taxes: "Taxes", deductions: "Benefits and deductions" };
const GROUPS: [Part, keyof Sums, string, Slice?][] = [
  ["pay", "gross", "Earnings"],
  ["tax", "taxes", "Taxes", "taxes"],
  ["deduction", "deductions", "Benefits and deductions", "deductions"],
];
const EMPLOYER: [Part, keyof Sums, string][] = [
  ["employer_tax", "employer_taxes", "Employer taxes"],
  ["contribution", "contributions", "Employer contributions"],
];

/** The take-home pay as a ring, and every line that leads to it. */
export function ResultPanel({ result, message, typed }: { result?: Result; message: string; typed: Typed }) {
  if (!result) {
    return (
      <section className="plan-card" aria-label="Result">
        <p className="error" role="alert">
          {message}
        </p>
      </section>
    );
  }
  const { check, year } = result;
  const taxYear = typed.pay_day.slice(0, 4);
  const notes = [...result.problems, ...result.notes, ...result.warnings];
  return (
    <section className="plan-card calculator-result" aria-label="Result">
      <p className="error" role="alert">
        {message}
      </p>
      <div className={message ? "calculator-paper result-old" : "calculator-paper"}>
        <Ring sums={check} />
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">
                  <span className="visually-hidden">What</span>
                </th>
                <th className="number">This paycheck</th>
                <th className="number">Full year</th>
              </tr>
            </thead>
            {GROUPS.map(([part, sum, name, slice]) => (
              <Group key={part} result={result} part={part} sum={sum} name={name} slice={slice} />
            ))}
            <tbody>
              <tr className="total take-home">
                <td>
                  <span className="swatch slice-net" />
                  Take-home pay
                </td>
                <td className="number">{amount(check.net)}</td>
                <td className="number">{amount(year.net)}</td>
              </tr>
            </tbody>
          </table>
        </div>
        {(check.employer_taxes > 0 || check.contributions > 0) && (
          <details>
            <summary>What the employer pays on top: {dollars(check.employer_taxes + check.contributions)}</summary>
            <div className="table-frame list">
              <table>
                <thead>
                  <tr>
                    <th scope="col">
                      <span className="visually-hidden">What</span>
                    </th>
                    <th className="number">This paycheck</th>
                    <th className="number">Full year</th>
                  </tr>
                </thead>
                {EMPLOYER.map(([part, sum, name]) => (
                  <Group key={part} result={result} part={part} sum={sum} name={name} />
                ))}
              </table>
            </div>
          </details>
        )}
        {notes.length > 0 && (
          <ul className="notes hint">
            {notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        )}
        <p className="hint">
          {result.earlier > 0 && `This paycheck counts on from the ${dollars(result.earlier)} paid earlier in ${taxYear}. `}
          Full year is {PER_YEAR[typed.frequency]} paychecks like this one in {taxYear}, with extra pay once. Taxes are what an employer
          withholds, by the same tables as Payroll. The tax return can come out differently.
        </p>
      </div>
    </section>
  );
}

function Group({ result, part, sum, name, slice }: { result: Result; part: Part; sum: keyof Sums; name: string; slice?: Slice }) {
  const lines = result.lines.filter((line) => line.part === part);
  return (
    <tbody>
      <tr className="total">
        <td>
          {slice && <span className={`swatch slice-${slice}`} />}
          {name}
        </td>
        <td className="number">{amount(result.check[sum])}</td>
        <td className="number">{amount(result.year[sum])}</td>
      </tr>
      {lines.map((line, index) => (
        <tr key={index} className="part">
          <td className="about">
            {line.name}
            {line.minutes && line.rate !== null ? (
              <span className="hint">
                {hours(line.minutes)} h at {dollars(line.rate)}
              </span>
            ) : null}
          </td>
          <td className="number">{amount(line.amount)}</td>
          <td className="number">{amount(line.year)}</td>
        </tr>
      ))}
    </tbody>
  );
}

const RADIUS = 78;
const AROUND = 2 * Math.PI * RADIUS;
const GAP = 2;

/** Where the pay goes. Hovering a part shows it in the middle, and the table has the same numbers. */
function Ring({ sums }: { sums: Sums }) {
  const [hovered, setHovered] = useState<Slice>();
  const whole = sums.gross;
  const parts = (Object.keys(SLICES) as Slice[]).filter((slice) => sums[slice] > 0);
  const middle = hovered && parts.includes(hovered) ? hovered : "net";
  let from = 0;
  return (
    <div className="ring">
      <svg viewBox="0 0 200 200" role="img" aria-label={`Of ${dollars(whole)}, ${parts.map((part) => `${dollars(sums[part])} is ${SLICES[part].toLowerCase()}`).join(", ")}`}>
        <circle className="ring-empty" cx="100" cy="100" r={RADIUS} />
        {parts.map((part) => {
          const length = (sums[part] / whole) * AROUND;
          const start = from;
          from += length;
          return (
            <circle
              key={part}
              className={`ring-part slice-${part}`}
              cx="100"
              cy="100"
              r={RADIUS}
              transform="rotate(-90 100 100)"
              strokeDasharray={`${Math.max(length - (parts.length > 1 ? GAP : 0), 1)} ${AROUND}`}
              strokeDashoffset={-start}
              onPointerEnter={() => setHovered(part)}
              onPointerLeave={() => setHovered(undefined)}
            />
          );
        })}
      </svg>
      <div className="ring-middle">
        <span>{SLICES[middle]}</span>
        <strong>{dollars(sums[middle])}</strong>
        {whole > 0 && <span>{Math.round((sums[middle] / whole) * 100)}% of earnings</span>}
      </div>
    </div>
  );
}
