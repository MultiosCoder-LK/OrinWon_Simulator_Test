import { useState } from "react";
import { explain, post } from "../api";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { usePay } from "./context";
import { Check, stamp } from "./Parts";
import { ShowFigures } from "./PlaceTaxes";
import type { Finding, TaxUpdates } from "./types";

/** Update Tax Data: compares the figures here with the shared tax data file, and an admin accepts what is new. */
export function TaxUpdate() {
  const { path, revision, reload } = usePay();
  const [again, setAgain] = useState(0);
  const { data, error } = useLoaded<TaxUpdates>(`${path}/tax-updates`, revision + again);
  const { busy, error: problem, submit } = useSubmit();
  const refresh = () => setAgain((count) => count + 1);

  return (
    <>
      <Head title="Tax data" detail="Get the newest published federal, state and local figures. Nothing changes until you accept it.">
        <button
          data-writes
          type="button"
          className="button"
          disabled={!data || busy}
          onClick={() => void submit(() => post(`${path}/tax-updates`).then(refresh))}
        >
          {busy ? "Checking…" : "Update Tax Data"}
        </button>
      </Head>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      {error && <p>{explain(error)}</p>}
      {data?.latest && <Latest key={data.latest.id} update={data.latest} onChange={() => (refresh(), reload())} />}
    </>
  );
}

function Latest({ update, onChange }: { update: NonNullable<TaxUpdates["latest"]>; onChange: () => void }) {
  const { path } = usePay();
  const { busy, error, submit } = useSubmit();
  const [left, setLeft] = useState<Set<number>>(new Set());
  // Only the places with something to say.
  const lookups = update.places.filter((one) => one.findings.length > 0 || one.message);
  const confirmed = update.places.reduce((sum, one) => sum + one.confirmed, 0);
  const open = lookups.flatMap((one) => one.findings).filter((one) => !one.decision);
  const chosen = open.filter((one) => !left.has(one.id)).map((one) => one.id);
  const send = (url: string, body = {}) => submit(() => post(`${path}/tax-updates/${url}`, body).then(onChange));
  const toggle = (id: number, on: boolean) =>
    setLeft((before) => {
      const next = new Set(before);
      if (on) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <section className="plan-card tax-topic">
      <h3>Shared tax data file</h3>
      <p role="status">
        {confirmed.toLocaleString()} figures here are the same as in the file of {showDay(update.published)}.{" "}
        {lookups.some((one) => one.findings.length > 0) ? "The rest is below." : "Nothing is new."} Checked by {update.by} on{" "}
        {stamp(update.started_at)}.
      </p>
      {lookups.length > 0 && (
        <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Place</th>
              <th scope="col">Result</th>
            </tr>
          </thead>
          <tbody>
            {lookups.map((one) => (
              <tr key={one.place}>
                <td>{one.name}</td>
                <td className="wrap">
                  {[one.findings.length > 0 && `${one.findings.length} new or different`, one.confirmed > 0 && `${one.confirmed} already right`]
                    .filter(Boolean)
                    .join("; ")}
                  {one.message.split("\n").map((line) => line && <div key={line}>{line}</div>)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
      {open.length > 0 && (
        <>
          <h4>To decide</h4>
          {lookups.map((one) =>
            one.findings
              .filter((finding) => !finding.decision)
              .map((finding) => (
                <Found
                  key={finding.id}
                  finding={finding}
                  place={one.name}
                  checked={!left.has(finding.id)}
                  onCheck={(on) => toggle(finding.id, on)}
                />
              )),
          )}
          <p className="error" role="alert">
            {error}
          </p>
          <div className="group-actions">
            <button
              data-writes
              type="button"
              className="button"
              disabled={busy || chosen.length === 0}
              onClick={() => send("findings", { findings: chosen, accept: true })}
            >
              Accept {chosen.length} checked
            </button>
            <button
              data-writes
              type="button"
              className="button button-quiet"
              disabled={busy || chosen.length === 0}
              onClick={() => send("findings", { findings: chosen, accept: false })}
            >
              Decline {chosen.length} checked
            </button>
          </div>
        </>
      )}
      {open.length === 0 && error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

function Found({
  finding,
  place,
  checked,
  onCheck,
}: {
  finding: Finding;
  place: string;
  checked: boolean;
  onCheck: (on: boolean) => void;
}) {
  const { before, before_year, figures, year } = finding;
  const same = JSON.stringify(sorted(before)) === JSON.stringify(sorted(figures));
  return (
    <div className="tax-finding">
      <Check label={`${place}: ${finding.title}, ${year}`} checked={checked} onChange={onCheck} />
      <p className="hint">
        {same
          ? `The figures of ${before_year} also count for ${year}.`
          : before_year === year
            ? `Different from the figures of ${year} here now.`
            : `New for ${year}. The latest here are from ${before_year}.`}{" "}
        From{" "}
        <a href={finding.url} target="_blank" rel="noreferrer">
          {finding.source}
        </a>
      </p>
      {finding.note && <p className="hint">{finding.note}</p>}
      <details>
        <summary>{same ? "Show the figures" : "Compare"}</summary>
        <div className={same ? undefined : "tax-compare"}>
          {!same && before && (
            <div>
              <h4>{before_year === year ? "Now" : before_year}</h4>
              <ShowFigures figures={before} parent={finding.topic} />
            </div>
          )}
          <div>
            {!same && <h4>{before_year === year ? "Found" : year}</h4>}
            <ShowFigures figures={figures} parent={finding.topic} />
          </div>
        </div>
      </details>
    </div>
  );
}

/** The same names in the same order, so that two can be compared as text. */
function sorted(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sorted);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value)
        .sort(([one], [other]) => (one < other ? -1 : 1))
        .map(([name, each]) => [name, sorted(each)]),
    );
  }
  return value;
}
