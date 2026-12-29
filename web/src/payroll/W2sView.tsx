import { Printer } from "lucide-react";
import { useState } from "react";
import { explain, post } from "../api";
import { Select } from "../budget/Controls";
import { Dialog } from "../budget/Dialog";
import { amount } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { Go, usePay } from "./context";
import { NumbersButton, useNumbers } from "./Numbers";
import { Ask, Downloads, Field, Lines, Pick, Problems, stamp } from "./Parts";
import type { MyW2s, W2Details, W2Given, W2List, W2Status } from "./types";
import { W2Copies } from "./W2Form";

const STATUS: Record<W2Status, [string, string]> = {
  draft: ["Not issued", "pill-draft"],
  issued: ["Issued", "pill-final"],
  changed: ["Changed since", "pill-draft"],
};

function StatusPill({ status }: { status: W2Status }) {
  const [name, className] = STATUS[status];
  return <span className={`pill ${className}`}>{name}</span>;
}

/** Everyone's W-2 of a year, for admins. */
export function W2sView() {
  const { path, revision, reload } = usePay();
  const view = useView();
  const year = view.get("year");
  const { data, error } = useLoaded<W2List>(`${path}/w2s${year ? `?year=${encodeURIComponent(year)}` : ""}`, revision);
  const [editing, setEditing] = useState(false);
  const [done, setDone] = useState("");
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const ready = data.rows.filter((row) => row.status !== "issued" && row.problems.length === 0);
  const missing = [...new Set(data.rows.flatMap((row) => row.problems.map((problem) => (problem.startsWith("The employer") ? problem : `${row.form.employee.name}: ${problem}`))))];
  const { totals } = data;
  return (
    <>
      <Head title="Forms W-2" detail="From the paychecks of finished pay runs, by pay day.">
        <button data-writes type="button" className="button button-quiet" onClick={() => setEditing(true)}>
          Employer details
        </button>
        {data.rows.length > 0 && <Downloads from="w2-file" params={{ year: String(data.year) }} withNumbers />}
        {ready.length > 0 && (
          <Ask
            label={`Issue ${ready.length}`}
            title={`Issue ${ready.length} W-2${ready.length === 1 ? "" : "s"} for ${data.year}?`}
            action="Issue"
            className="button"
            onYes={async () => {
              const found = await post<{ issued: number }>(`${path}/w2s/${data.year}/issue`, {
                employees: ready.map((row) => row.employee_id),
              });
              setDone(`Issued ${found.issued}.`);
              reload();
            }}
          >
            Each employee with a login can then open and print their own. Nothing is sent to the Social Security Administration.
          </Ask>
        )}
      </Head>
      <p className="saved" role="status">
        {done}
      </p>
      <div className="plan-bar">
        <Select label="Year" value={data.year} onChange={(next) => view.set({ year: next })}>
          {[...new Set([data.year, ...data.years])]
            .sort((one, two) => two - one)
            .map((one) => (
              <option key={one}>{one}</option>
            ))}
        </Select>
      </div>
      <Problems title="Before these can be issued" items={missing} />
      <Problems title="Good to know" items={data.rows.length > 0 ? data.warnings : []} />
      {data.rows.length === 0 ? (
        <p className="empty">
          No finished pay run has a pay day in {data.year}. {data.warnings.slice(1).join(" ")}
        </p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Employee</th>
                <th scope="col">W-2</th>
                <th scope="col">Gets it</th>
                <th className="number">1 Wages</th>
                <th className="number">2 Income tax</th>
                <th className="number">4 Social Security</th>
                <th className="number">{data.year >= 2026 ? "TP " : ""}Tips</th>
                <th className="number">{data.year >= 2026 ? "TT " : ""}Premium</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row) => (
                <tr key={row.employee_id}>
                  <td>
                    <Go view="w2" params={{ year: data.year, id: row.employee_id }}>
                      {row.form.employee.name}
                    </Go>
                  </td>
                  <td>
                    <StatusPill status={row.status} />
                  </td>
                  <td>{row.online ? "Here" : "On paper"}</td>
                  {["1", "2", "4"].map((box) => (
                    <td key={box} className="number">
                      {amount(row.form.boxes[box] ?? 0)}
                    </td>
                  ))}
                  <td className="number">{amount(extra(row.form, "TP", "Cash tips reported"))}</td>
                  <td className="number">{amount(extra(row.form, "TT", "Qualified overtime"))}</td>
                </tr>
              ))}
              <tr className="total">
                <td>Total</td>
                <td />
                <td />
                {["1", "2", "4"].map((box) => (
                  <td key={box} className="number">
                    {amount(totals.boxes[box] ?? 0)}
                  </td>
                ))}
                {[
                  ["TP", "Cash tips reported"],
                  ["TT", "Qualified overtime"],
                ].map(([code, label]) => (
                  <td key={code} className="number">
                    {amount(data.rows.reduce((sum, row) => sum + Math.round(extra(row.form, code!, label!) * 100), 0) / 100)}
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
      {data.rows.length > 0 && (
        <section className="plan-card">
          <h3>Totals for Form W-3</h3>
          <dl className="facts w2-totals">
            {[
              ["Forms", String(totals.count)],
              ["1 Wages, tips, other", amount(totals.boxes["1"] ?? 0)],
              ["2 Federal income tax", amount(totals.boxes["2"] ?? 0)],
              ["3 Social security wages", amount(totals.boxes["3"] ?? 0)],
              ["4 Social security tax", amount(totals.boxes["4"] ?? 0)],
              ["5 Medicare wages and tips", amount(totals.boxes["5"] ?? 0)],
              ["6 Medicare tax", amount(totals.boxes["6"] ?? 0)],
              ["7 Social security tips", amount(totals.boxes["7"] ?? 0)],
              ...totals.box12.map((item) => [`12 code ${item.code}`, amount(item.amount)]),
              ["17 State income tax", amount(totals.state_tax)],
              ["19 Local income tax", amount(totals.local_tax)],
            ].map(([name, value]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          <p className="hint">
            Employees must have theirs by {showDay(data.due)}, and the Social Security Administration needs Copy A by the same day.
            File that there, with full Social Security numbers. The download can have them. This site files nothing.
          </p>
        </section>
      )}
      {editing && <EmployerDialog list={data} onClose={() => setEditing(false)} />}
    </>
  );
}

/** Tips or the overtime premium: a code from 2026, and text in box 14 before. */
function extra(form: W2Details["form"], code: string, label: string): number {
  return (
    form.box12.find((item) => item.code === code)?.amount ?? form.box14.find((item) => item.label === label)?.amount ?? 0
  );
}

function EmployerDialog({ list, onClose }: { list: W2List; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const [typed, setTyped] = useState({
    name: list.employer.name,
    ein: list.employer.ein,
    address: list.employer.address,
    full_ssn: list.employer.full_ssn,
  });
  const [states, setStates] = useState<Record<string, string>>(
    Object.fromEntries(list.states.map(({ state }) => [state, list.employer.states[state] ?? ""])),
  );
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  return (
    <Dialog
      title="Employer details"
      action="Save"
      onSubmit={() => post(`${path}/employer`, { ...typed, states }).then(reload)}
      onClose={onClose}
    >
      <Field label="Name on tax forms" required value={typed.name} onChange={(name) => change({ name })} />
      <Field
        label="Employer identification number (EIN)"
        placeholder="12-3456789"
        maxLength={12}
        value={typed.ein}
        onChange={(ein) => change({ ein })}
      />
      <Lines label="Address with ZIP code" value={typed.address} onChange={(address) => change({ address })} />
      <Pick
        label="Social Security numbers on employees' W-2s"
        hint="The IRS allows both on copies for employees. What you file with the government needs the full number."
        value={typed.full_ssn ? "full" : "masked"}
        onChange={(choice) => change({ full_ssn: choice === "full" })}
      >
        <option value="masked">Masked, as XXX-XX-1234</option>
        <option value="full">Full number</option>
      </Pick>
      {Object.keys(states).map((state) => (
        <Field
          key={state}
          label={`State ID number, ${state}`}
          value={states[state]!}
          onChange={(number) => setStates((before) => ({ ...before, [state]: number }))}
        />
      ))}
      <Pick label="Add another state" value="" onChange={(state) => state && setStates((before) => ({ ...before, [state]: "" }))}>
        <option value="">Choose one</option>
        {basics.states
          .filter((state) => !(state in states))
          .map((state) => (
            <option key={state}>{state}</option>
          ))}
      </Pick>
    </Dialog>
  );
}

function PrintButton() {
  return (
    <button type="button" className="button with-icon" onClick={() => window.print()}>
      <Printer size={18} aria-hidden />
      Print
    </button>
  );
}

/** One employee's W-2, for admins. */
export function W2View({ id, year }: { id: string; year: string }) {
  const { path, revision, reload } = usePay();
  const { data, error } = useLoaded<W2Details>(`${path}/w2s/${encodeURIComponent(year)}/${encodeURIComponent(id)}`, revision);
  const [wantsNew, setWantsNew] = useState(false);
  const [adding, setAdding] = useState(false);
  const { busy, error: problem, submit } = useSubmit();
  const numbers = useNumbers([Number(id)]);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const here = `${path}/w2s/${data.form.year}/${data.form.employee.id}`;
  const showsNew = !data.issued || (wantsNew && data.status === "changed");
  const form = showsNew ? data.form : data.issued!.form;
  // One that was issued with another number keeps it, so there is nothing to show.
  const isMasked = form.employee.ssn.startsWith("X") && form.employee.ssn === data.form.employee.ssn;
  const shown = { ...form, employee: { ...form.employee, ssn: numbers.of(form.employee.id, form.employee.ssn) } };
  return (
    <article className="record w2-view">
      <Head
        title={
          <>
            {data.form.employee.name}, W-2 for {data.form.year} <StatusPill status={data.status} />
          </>
        }
        detail={data.issued && `Issued ${stamp(data.issued.at)} by ${data.issued.who}.`}
      >
        <Go view="employee" params={{ id: data.form.employee.id }} className="button button-quiet">
          Employee
        </Go>
        {isMasked && <NumbersButton numbers={numbers} />}
        <button data-writes type="button" className="button button-quiet" onClick={() => setAdding(true)}>
          Add an amount
        </button>
        {data.issued && (
          <Ask
            label="Take back"
            title={`Take back the W-2 of ${data.form.employee.name}?`}
            action="Take back"
            onYes={() => post(`${here}/withdraw`).then(reload)}
          >
            They can't open it any more until you issue it again. A copy they printed stays with them.
          </Ask>
        )}
        {data.status !== "issued" && data.problems.length === 0 && (
          <Ask
            label={data.issued ? "Issue again" : "Issue"}
            title={`Issue the W-2 of ${data.form.employee.name}?`}
            action="Issue"
            className="button"
            onYes={() => post(`${path}/w2s/${data.form.year}/issue`, { employees: [data.form.employee.id] }).then(reload)}
          >
            They can then open and print it.
            {data.mark &&
              ` It will say ${data.mark}, because it takes the place of an earlier one. If the earlier one was already filed with the Social Security Administration, a change there needs Form W-2c.`}
          </Ask>
        )}
        {!showsNew && <PrintButton />}
      </Head>
      <p className="error" role="alert">
        {problem}
      </p>
      <Problems title="Before it can be issued" items={data.problems} />
      {data.status === "changed" && data.issued && (
        <section className="scenario-bar">
          <p>Paychecks or details changed since this was issued. The employee still sees the one that was issued.</p>
          <button type="button" className="button button-quiet" onClick={() => setWantsNew(!wantsNew)}>
            {showsNew ? "Show the issued one" : "Show how it is now"}
          </button>
        </section>
      )}
      {data.entries.length > 0 && (
        <section className="plan-card">
          <h3>Added by hand</h3>
          <ul className="item-list">
            {data.entries.map((entry) => (
              <li key={entry.id}>
                <span>Box {data.boxes[entry.box] ?? entry.box}</span>
                <span>
                  {entry.label} {amount(entry.amount)}
                </span>
                <button data-writes
                  type="button"
                  className="text-button"
                  disabled={busy}
                  onClick={() => void submit(() => post(`${here}/entries/${entry.id}/delete`).then(reload))}
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <W2Copies form={shown} mark={showsNew ? "NOT ISSUED YET" : data.issued!.mark} limits={data} />
      {adding && <EntryDialog here={here} boxes={data.boxes} onClose={() => setAdding(false)} />}
    </article>
  );
}

function EntryDialog({ here, boxes, onClose }: { here: string; boxes: Record<string, string>; onClose: () => void }) {
  const { reload } = usePay();
  const [box, setBox] = useState(boxes["12DD"] ? "12DD" : Object.keys(boxes)[0]!);
  const [typed, setTyped] = useState("");
  const [label, setLabel] = useState("");
  return (
    <Dialog
      title="Add an amount to the W-2"
      action="Add"
      onSubmit={() => post(`${here}/entries`, { box, label, amount: typed }).then(reload)}
      onClose={onClose}
    >
      <Pick label="Box" value={box} onChange={setBox}>
        {Object.entries(boxes).map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
      </Pick>
      {box === "14" && <Field label="What it is" required maxLength={40} placeholder="Union dues" value={label} onChange={setLabel} />}
      <Field label="Amount" inputMode="decimal" required placeholder="1200.00" value={typed} onChange={setTyped} />
      <p className="hint">For what isn't on paychecks. It doesn't change wages or taxes in boxes 1 to 6.</p>
    </Dialog>
  );
}

/** The W-2s of whoever is logged in, and whether they want them here instead of on paper. */
export function MyW2List() {
  const { path, revision, reload } = usePay();
  const { data, error } = useLoaded<MyW2s>(`${path}/me/w2s`, revision);
  const [asking, setAsking] = useState(false);
  const { busy, error: problem, submit } = useSubmit();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const choose = (online: boolean) => post(`${path}/me/w2-choice`, { online }).then(reload);
  return (
    <section className="plan-card">
      <h3>My W-2s</h3>
      {data.rows.length === 0 ? (
        <p className="empty">None yet. Your employer issues them in January for the year before.</p>
      ) : (
        <ul className="item-list">
          {data.rows.map((row) => (
            <li key={row.year}>
              <Go view="w2" params={{ year: row.year }}>
                Form W-2 for {row.year}
              </Go>
              <span className="hint">
                Issued {stamp(row.at)}
                {row.mark && `, ${row.mark.toLowerCase()}`}
              </span>
            </li>
          ))}
        </ul>
      )}
      <div className="scenario-bar">
        <p>
          {data.online ? "You get your W-2 here instead of on paper." : "You also get your W-2 on paper."}
          {data.chosen && ` You chose this ${stamp(data.chosen)}.`}
        </p>
        {data.online ? (
          <button type="button" className="button button-quiet" disabled={busy} onClick={() => void submit(() => choose(false))}>
            Get it on paper
          </button>
        ) : (
          <button type="button" className="button button-quiet" onClick={() => setAsking(true)}>
            Get it only here
          </button>
        )}
      </div>
      <p className="error" role="alert">
        {problem}
      </p>
      {asking && (
        <Dialog title="Get your W-2 only here?" action="I agree" onSubmit={() => choose(true)} onClose={() => setAsking(false)}>
          <ul className="notes">
            <li>Without your agreement you get a paper W-2.</li>
            <li>This counts for every year from now on, until you change it or leave the company.</li>
            <li>
              You can go back to paper on this page at any time. It counts from that moment and not for a W-2 that was issued before.
              The page then shows the day you changed it.
            </li>
            <li>You can ask an admin for a paper copy whenever you want. That doesn't take your agreement back.</li>
            <li>Ask an admin to correct your name or address, and tell them your email if it changes.</li>
            <li>You need a web browser, and a printer if you file on paper. Your W-2 stays here at least until October 15.</li>
            <li>You may have to print it and attach it to a federal, state or local tax return.</li>
          </ul>
        </Dialog>
      )}
    </section>
  );
}

/** An employee's own W-2, as it was issued to them. */
export function MyW2({ year }: { year: string }) {
  const { path } = usePay();
  const { data, error } = useLoaded<W2Given>(`${path}/me/w2s/${encodeURIComponent(year)}`);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <article className="record w2-view">
      <Head title={`Form W-2 for ${year}`} detail={`Issued ${stamp(data.issued.at)}. Prints copies B and C, and copy 2 for a state or city.`}>
        <Go view="home" className="button button-quiet">
          Back to my pay
        </Go>
        <PrintButton />
      </Head>
      <W2Copies form={data.issued.form} mark={data.issued.mark} limits={data} />
    </article>
  );
}
