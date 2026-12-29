import { ChevronDown, ChevronRight } from "lucide-react";
import { Fragment, useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { Go, usePay } from "./context";
import { Ask, EntryLink, EntryTable, Field, hours, Pick, Problems, span } from "./Parts";
import { RunPill } from "./RunsView";
import type { Check, Part, PayLine, RunDetails, Sums } from "./types";

const COLUMNS: [keyof Sums, string][] = [
  ["gross", "Gross pay"],
  ["deductions", "Deductions"],
  ["taxes", "Taxes"],
  ["net", "Net pay"],
  ["employer_taxes", "Employer taxes"],
  ["contributions", "Contributions"],
];
export const PARTS: Record<Part, string> = {
  pay: "Pay",
  deduction: "Deductions",
  tax: "Taxes withheld",
  employer_tax: "Employer taxes",
  contribution: "Employer contributions",
};

/** One pay run: a draft to check and finish, or what was paid. */
export function RunView({ id }: { id: string }) {
  const { path, revision, reload } = usePay();
  const view = useView();
  const { data: run, error } = useLoaded<RunDetails>(`${path}/runs/${encodeURIComponent(id)}`, revision);
  const [open, setOpen] = useState<number>();
  const [adding, setAdding] = useState(false);
  const [dating, setDating] = useState(false);
  const [made, setMade] = useState<string[]>();
  const { busy, error: problem, submit } = useSubmit();
  if (error) return <p>{explain(error)}</p>;
  if (!run) return null;
  const isDraft = run.status === "draft";
  const tab = view.get("tab") === "ledger" ? "ledger" : "people";
  const here = `${path}/runs/${run.id}`;
  const notes = run.checks.flatMap((check) => check.notes.map((note) => `${check.name}: ${note}`));
  const total = (key: keyof Sums) => run.checks.reduce((sum, check) => sum + Math.round(check[key] * 100), 0) / 100;
  const leaveOut = (employee: number, out: boolean) =>
    void submit(() => post(`${here}/leave-out`, { employee_id: employee, out }).then(reload));

  return (
    <article className="record">
      <Head
        title={
          <>
            {run.label} <RunPill status={run.status} />
          </>
        }
        detail={
          <>
            {run.kind === "extra" ? "Extra pay" : `For ${span(run)}`}, paid {showDay(run.pay_day)}
            {run.entry && ". Posted as "}
            <EntryLink entry={run.entry} />
          </>
        }
      >
        {isDraft && (
          <>
            <button data-writes type="button" className="button button-quiet" onClick={() => setAdding(true)}>
              Add pay
            </button>
            <button data-writes type="button" className="button button-quiet" onClick={() => setDating(true)}>
              Change pay day
            </button>
            <Ask
              label="Delete"
              title={`Delete ${run.label}?`}
              action="Delete"
              onYes={async () => {
                await post(`${here}/delete`);
                reload();
                view.go("home", {}, true);
              }}
            >
              Nothing has been posted yet. The exported hours stay ready for another pay run.
            </Ask>
            {run.problems.length === 0 && (
              <Ask
                label="Finish payroll"
                title={`Finish ${run.label}?`}
                action="Finish and post"
                className="button"
                onYes={async () => {
                  const done = await post<{ accounts: string[] }>(`${here}/finish`);
                  setMade(done.accounts);
                  reload();
                }}
              >
                This saves {run.checks.length} paycheck{run.checks.length === 1 ? "" : "s"} and posts them to the ledger on{" "}
                {showDay(run.pay_day)}. It doesn't send any money. You can void it later.
              </Ask>
            )}
          </>
        )}
        {run.status === "final" && (
          <Ask
            label="Void"
            title={`Void ${run.label}?`}
            action="Void"
            onYes={() => post(`${here}/void`).then(reload)}
          >
            This voids its journal entry, and its hours can be paid again in a new pay run. The paychecks stay on record as voided.
          </Ask>
        )}
      </Head>
      <p className="error" role="alert">
        {problem}
      </p>
      {made && made.length > 0 && (
        <section className="scenario-bar">
          <p>
            Posted. {made.length} new account{made.length === 1 ? "" : "s"} in the ledger: {made.join(", ")}.
          </p>
        </section>
      )}
      <Problems title="Before you can finish" items={run.problems} />
      <Problems title="Good to know" items={isDraft ? [...run.warnings, ...notes] : []} />

      <div className="subtabs" role="group" aria-label="Details">
        <button type="button" aria-pressed={tab === "people"} onClick={() => view.set({ tab: null })}>
          Paychecks
        </button>
        <button type="button" aria-pressed={tab === "ledger"} onClick={() => view.set({ tab: "ledger" })}>
          Ledger entry
        </button>
      </div>

      {tab === "ledger" ? (
        run.posting.length > 0 ? (
          <EntryTable lines={run.posting} />
        ) : (
          <p className="empty">Nothing to post yet.</p>
        )
      ) : run.checks.length === 0 ? (
        <p className="empty">{run.kind === "extra" ? "Choose Add pay to say who gets what." : "Nobody has pay in this period yet."}</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Employee</th>
                {COLUMNS.map(([key, name]) => (
                  <th key={key} className="number">
                    {name}
                  </th>
                ))}
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {run.checks.map((check) => (
                <Fragment key={check.employee_id}>
                  <tr>
                    <td>
                      <button
                        type="button"
                        className="text-button with-icon"
                        aria-expanded={open === check.employee_id}
                        onClick={() => setOpen(open === check.employee_id ? undefined : check.employee_id)}
                      >
                        {open === check.employee_id ? <ChevronDown size={16} aria-hidden /> : <ChevronRight size={16} aria-hidden />}
                        {check.name}
                      </button>
                    </td>
                    {COLUMNS.map(([key]) => (
                      <td key={key} className="number">
                        {amount(check[key])}
                      </td>
                    ))}
                    <td className="number">
                      {isDraft ? (
                        <button data-writes type="button" className="text-button" disabled={busy} onClick={() => leaveOut(check.employee_id, true)}>
                          Leave out
                        </button>
                      ) : (
                        <Go view="statement" params={{ id: check.id }}>
                          Pay statement
                        </Go>
                      )}
                    </td>
                  </tr>
                  {open === check.employee_id && (
                    <tr>
                      <td colSpan={COLUMNS.length + 2} className="wrap">
                        <CheckLines check={check} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
              <tr className="total">
                <td>Total</td>
                {COLUMNS.map(([key]) => (
                  <td key={key} className="number">
                    {amount(total(key))}
                  </td>
                ))}
                <td />
              </tr>
            </tbody>
          </table>
        </div>
      )}

      {isDraft && run.additions.length > 0 && (
        <section className="plan-card">
          <h3>Added to this run</h3>
          <Added run={run} onRemove={(addition) => void submit(() => post(`${here}/additions/${addition}/delete`).then(reload))} />
        </section>
      )}
      {isDraft && run.left_out.length > 0 && (
        <section className="plan-card">
          <h3>Left out</h3>
          <ul className="item-list">
            {run.left_out.map((person) => (
              <li key={person.id}>
                <span>{person.name}</span>
                <span className="hint">Exported hours wait for the next pay run. A salary doesn't.</span>
                <button data-writes type="button" className="text-button" disabled={busy} onClick={() => leaveOut(person.id, false)}>
                  Pay after all
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {adding && <AddDialog here={here} onClose={() => setAdding(false)} />}
      {dating && <PayDayDialog here={here} day={run.pay_day} onClose={() => setDating(false)} />}
    </article>
  );
}

function CheckLines({ check }: { check: Check }) {
  return (
    <div className="check-lines">
      {(Object.keys(PARTS) as Part[]).map((part) => {
        const lines = check.lines.filter((line) => line.part === part);
        return (
          lines.length > 0 && (
            <div key={part}>
              <h4>{PARTS[part]}</h4>
              <dl>
                {lines.map((line, index) => (
                  <Fragment key={index}>
                    <dt>
                      {line.name} <span className="hint">{describe(line)}</span>
                    </dt>
                    <dd>{amount(line.amount)}</dd>
                  </Fragment>
                ))}
              </dl>
            </div>
          )
        );
      })}
    </div>
  );
}

/** What an amount was worked out from. */
export function describe(line: PayLine): string {
  if (line.minutes && line.rate !== null) {
    const premium = line.premium ? ` (${amount(line.premium)} premium)` : "";
    // Added pay comes on top of what the same hours have on another line.
    return `${hours(line.minutes)} h at ${rate(line.rate)}${line.code.startsWith("+") ? " more" : ""}${premium}`;
  }
  if (line.tip_code) return [`occupation ${line.tip_code}`, line.memo].filter(Boolean).join(", ");
  if (line.base !== null) return `on ${amount(line.base)}`;
  return line.memo;
}

function rate(value: number): string {
  return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}

function Added({ run, onRemove }: { run: RunDetails; onRemove: (id: number) => void }) {
  const { codes } = usePay().basics;
  return (
    <ul className="item-list">
      {run.additions.map((item) => (
        <li key={item.id}>
          <span>{item.name}</span>
          <span>
            {codes[item.code]} {amount(item.amount)}{" "}
            <span className="hint">
              {[item.tip_code && `occupation ${item.tip_code}`, item.memo].filter(Boolean).join(", ")}
            </span>
          </span>
          <button data-writes type="button" className="text-button" onClick={() => onRemove(item.id)}>
            Remove
          </button>
        </li>
      ))}
    </ul>
  );
}

const HINTS: Record<string, string> = {
  TIPS: "Tips that customers paid the company, such as by card. They are taxed and paid out. A service charge that customers have to pay isn't a tip.",
  CTIPS: "Cash that the employee told you they got. It is taxed, but not paid again. Tips under $20 in a month don't have to be reported.",
  REIMB: "Expenses paid back aren't taxed.",
};

/** The Treasury Tipped Occupation Code for box 14b of Form W-2. */
export function OccupationPick({ value, onChange }: { value: string; onChange: (code: string) => void }) {
  const { tip_codes } = usePay().basics;
  return (
    <Pick label="Tipped occupation" hint="Goes in box 14b of the W-2." value={value} onChange={onChange}>
      <option value="">None chosen</option>
      {Object.entries(tip_codes)
        .sort(([one], [two]) => one.localeCompare(two))
        .map(([code, name]) => (
          <option key={code} value={code}>
            {code} {name}
          </option>
        ))}
    </Pick>
  );
}

function AddDialog({ here, onClose }: { here: string; onClose: () => void }) {
  const { basics, reload } = usePay();
  const [employee, setEmployee] = useState("");
  const [code, setCode] = useState(basics.additions[0]!);
  const [typed, setTyped] = useState("");
  const [memo, setMemo] = useState("");
  const [occupation, setOccupation] = useState("");
  const isTip = basics.tips.includes(code);
  return (
    <Dialog
      title="Add pay"
      action="Add"
      ready={employee !== ""}
      onSubmit={() =>
        post(`${here}/additions`, {
          employee_id: Number(employee),
          code,
          amount: typed,
          memo,
          tip_code: isTip ? occupation : "",
        }).then(reload)
      }
      onClose={onClose}
    >
      <Pick
        label="Employee"
        value={employee}
        onChange={(id) => {
          setEmployee(id);
          setOccupation(basics.employees.find((person) => String(person.id) === id)?.tip_code ?? "");
        }}
      >
        <option value="">Choose</option>
        {basics.employees.map((person) => (
          <option key={person.id} value={person.id}>
            {person.name}
          </option>
        ))}
      </Pick>
      <div className="pair">
        <Pick label="What for" value={code} onChange={setCode}>
          {basics.additions.map((key) => (
            <option key={key} value={key}>
              {basics.codes[key]}
            </option>
          ))}
        </Pick>
        <Field label="Amount" inputMode="decimal" required placeholder="500.00" value={typed} onChange={setTyped} />
      </div>
      {isTip && <OccupationPick value={occupation} onChange={setOccupation} />}
      <Field label="Note" value={memo} onChange={setMemo} />
      <p className="hint">{HINTS[code] ?? "Withheld at the flat 22% rate."}</p>
    </Dialog>
  );
}

function PayDayDialog({ here, day, onClose }: { here: string; day: string; onClose: () => void }) {
  const { reload } = usePay();
  const [payDay, setPayDay] = useState(day);
  return (
    <Dialog
      title="Change the pay day"
      action="Save"
      onSubmit={() => post(`${here}/pay-day`, { pay_day: payDay }).then(reload)}
      onClose={onClose}
    >
      <Field label="Pay day" type="date" required value={payDay} onChange={setPayDay} hint="Its year decides which tax tables count." />
    </Dialog>
  );
}
