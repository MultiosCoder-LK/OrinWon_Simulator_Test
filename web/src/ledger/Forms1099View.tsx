import { Download, Printer } from "lucide-react";
import { useState } from "react";
import { explain, post } from "../api";
import { Select } from "../budget/Controls";
import { Dialog } from "../budget/Dialog";
import { Ask, Field, Pick, Problems, stamp } from "../payroll/Parts";
import { useRights } from "../rights";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { amount, dollars } from "./amounts";
import { Go, useLedger, useMay, useView } from "./context";
import { showDay } from "./days";
import { Head, Menu } from "./Parts";
import type { Box1099, Details1099, Form1099, FormKind, List1099, Status1099 } from "./types";
import { PAID_FOR, PlaceFields, VendorTax } from "./VendorTax";

const STATUS: Record<Status1099, [string, string]> = {
  draft: ["Not issued", "pill-open"],
  issued: ["Issued", "pill-paid"],
  changed: ["Changed since", "pill-overdue"],
  none: ["No 1099", ""],
};
const NAMES: Record<FormKind, string> = { nec: "1099-NEC", misc: "1099-MISC" };
const KINDS: FormKind[] = ["nec", "misc"];

function Pill({ status }: { status: Status1099 }) {
  const [name, className] = STATUS[status];
  return <span className={`pill ${className}`}>{name}</span>;
}

function kindsOf(forms: Partial<Record<FormKind, Form1099>>): string {
  return KINDS.filter((kind) => forms[kind])
    .map((kind) => NAMES[kind])
    .join(", ");
}

/** What a vendor's forms report as pay, without the parts and the tax that are in it. */
function reported(forms: Partial<Record<FormKind, Form1099>>, boxes: Box1099[]): number {
  const income = boxes.filter((box) => box.kind === "income");
  return KINDS.reduce((sum, kind) => sum + income.reduce((all, box) => all + (forms[kind]?.boxes[box.key] ?? 0), 0), 0);
}

function Years({ year, years }: { year: number; years: number[] }) {
  const view = useView();
  return (
    <Select label="Year" value={year} onChange={(next) => view.set({ year: next })}>
      {[...new Set([year, ...years, 2027, 2026, 2025, 2024, 2023, 2022, 2021, 2020])]
        .sort((one, two) => two - one)
        .map((one) => (
          <option key={one}>{one}</option>
        ))}
    </Select>
  );
}

/** Everyone who was paid in a year, and who of them gets a 1099. */
export function Forms1099View() {
  const { path, revision, reload } = useLedger();
  const view = useView();
  const may = useMay();
  const { isAdmin } = useRights();
  const year = view.get("year");
  const { data, error } = useLoaded<List1099>(`${path}/1099s${year ? `?year=${encodeURIComponent(year)}` : ""}`, revision);
  const [dialog, setDialog] = useState<"payer" | "accounts" | null>(null);
  const [showsAll, setShowsAll] = useState(false);
  const [done, setDone] = useState("");
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const wanted = data.rows.filter((row) => row.status !== "none");
  const others = data.rows.filter((row) => row.status === "none");
  const ready = wanted.filter((row) => row.status !== "issued" && row.problems.length + row.warnings.length === 0);
  const isBlocked = data.payer_problems.length > 0;
  const missing = [
    ...data.payer_problems,
    ...[...new Set(wanted.flatMap((row) => [...row.problems, ...row.warnings]))].map((problem) => {
      const names = wanted.filter((row) => row.problems.includes(problem) || row.warnings.includes(problem)).map((row) => row.name);
      return `${problem} (${names.length > 4 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : names.join(", ")})`;
    }),
  ];
  const issued = wanted.some((row) => row.issued);
  const hasState = wanted.some((row) => KINDS.some((kind) => row.forms[kind]?.state));
  const file = (format: string, full: boolean) => `${path}/1099-file?year=${data.year}&format=${format}${full ? "&full=true" : ""}`;
  return (
    <div className={may("full", "1099s") ? "forms-1099" : "forms-1099 read-only"}>
      <Head title="Vendor 1099s" detail="From the bill payments of the year. What was paid by credit card doesn't count, because the card company reports it.">
        <button data-writes type="button" className="button button-quiet" onClick={() => setDialog("payer")}>
          Payer details
        </button>
        <button data-writes type="button" className="button button-quiet" onClick={() => setDialog("accounts")}>
          Accounts
        </button>
        {issued && (
          <Menu
            className="button button-quiet with-icon"
            label={
              <>
                <Download size={18} aria-hidden />
                Download
              </>
            }
          >
            <a href={file("xlsx", false)}>Excel</a>
            <a href={file("csv", false)}>CSV</a>
            {isAdmin && <a href={file("xlsx", true)}>Excel with full numbers</a>}
            {isAdmin && <a href={file("csv", true)}>CSV with full numbers</a>}
            {isAdmin && hasState && (
              <a href={`${path}/1099-pdf?year=${data.year}&for_state=true`} target="_blank" rel="noreferrer">
                Copies for the state (PDF)
              </a>
            )}
          </Menu>
        )}
        {issued && (
          <a className="button button-quiet with-icon" href={`${path}/1099-pdf?year=${data.year}`} target="_blank" rel="noreferrer">
            <Printer size={18} aria-hidden />
            Print all
          </a>
        )}
        {ready.length > 0 && !isBlocked && (
          <Ask
            label={`Issue ${ready.length}`}
            title={`Issue the 1099s of ${ready.length} vendor${ready.length === 1 ? "" : "s"} for ${data.year}?`}
            action="Issue"
            className="button"
            onYes={async () => {
              const found = await post<{ issued: number }>(`${path}/1099s/${data.year}/issue`, {
                parties: ready.map((row) => row.party_id),
              });
              setDone(`Issued ${found.issued}.`);
              reload();
            }}
          >
            {!data.is_over && `${data.year} isn't over, so later payments can still change them. `}
            This keeps them as they are now, ready to print. Nothing is sent to the vendors or to the IRS.
          </Ask>
        )}
      </Head>
      <p className="saved" role="status">
        {done}
      </p>
      <div className="plan-bar">
        <Years year={data.year} years={data.years} />
      </div>
      <section className="plan-card">
        <h3>Rules for {data.year}</h3>
        <ul className="notes">
          {data.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      </section>
      <Problems title="Still needed" items={missing} />
      {wanted.length === 0 ? (
        <p className="empty">Nobody gets a 1099 for {data.year}.</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Vendor</th>
                <th scope="col">Form</th>
                <th scope="col">Status</th>
                <th className="number">Paid</th>
                <th className="number">Reported</th>
              </tr>
            </thead>
            <tbody>
              {wanted.map((row) => (
                <tr key={row.party_id}>
                  <td>
                    <Go view="1099" params={{ id: row.party_id, year: data.year }}>
                      {row.name}
                    </Go>
                  </td>
                  <td>{kindsOf(row.forms)}</td>
                  <td>
                    <Pill status={row.status} />
                  </td>
                  <td className="number">{amount(row.total)}</td>
                  <td className="number">{amount(reported(row.forms, data.boxes))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {others.length > 0 && (
        <section className="plan-card">
          <div className="card-head">
            <h3>Paid, but no 1099</h3>
            <button type="button" className="text-button" aria-expanded={showsAll} onClick={() => setShowsAll(!showsAll)}>
              {showsAll ? "Hide" : `Show ${others.length}`}
            </button>
          </div>
          {showsAll && (
            <div className="table-frame list">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Vendor</th>
                    <th scope="col">Why</th>
                    <th className="number">Paid</th>
                  </tr>
                </thead>
                <tbody>
                  {others.map((row) => (
                    <tr key={row.party_id}>
                      <td>
                        <Go view="1099" params={{ id: row.party_id, year: data.year }}>
                          {row.name}
                        </Go>
                      </td>
                      <td>{row.why}</td>
                      <td className="number">{amount(row.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
      {data.count > 0 && <Filing data={data} />}
      {dialog === "payer" && <PayerDialog list={data} onClose={() => setDialog(null)} />}
      {dialog === "accounts" && <AccountsDialog list={data} onClose={() => setDialog(null)} />}
    </div>
  );
}

function Filing({ data }: { data: List1099 }) {
  const { due } = data;
  const has = (kind: FormKind) => data.rows.some((row) => row.forms[kind]);
  return (
    <section className="plan-card">
      <h3>Totals and due dates</h3>
      <dl className="facts">
        <div>
          <dt>Forms</dt>
          <dd>{data.count}</dd>
        </div>
        {data.boxes
          .filter((box) => data.totals[box.key] && box.kind !== "check")
          .map((box) => (
            <div key={box.key}>
              <dt>
                {NAMES[box.form]} {box.number} {box.name}
              </dt>
              <dd>{amount(data.totals[box.key]!)}</dd>
            </div>
          ))}
      </dl>
      <ul className="notes">
        {has("nec") && <li>1099-NEC is due to the vendor and to the IRS by {showDay(due.nec)}.</li>}
        {has("misc") && (
          <li>
            1099-MISC is due to the vendor by {showDay(due.misc)}, or by {showDay(due.misc_attorney)} with an amount in box 8 or 10. The
            IRS needs it by {showDay(due.misc_paper)} on paper, or by {showDay(due.misc_online)} online.
          </li>
        )}
        <li>
          With {data.online_from} or more returns in the year, W-2s included, the IRS wants them online. This site files nothing. Type or
          copy them into the IRS's free website, IRIS, from the download with full numbers.
        </li>
        <li>Copy A for the IRS can't be printed here. On paper, the IRS only takes its own red forms, with Form 1096.</li>
      </ul>
    </section>
  );
}

function PayerDialog({ list, onClose }: { list: List1099; onClose: () => void }) {
  const { path, reload } = useLedger();
  const [typed, setTyped] = useState(list.payer);
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  return (
    <Dialog title="Payer details" action="Save" onSubmit={() => post(`${path}/1099-payer`, typed).then(reload)} onClose={onClose}>
      <Field label="Name on tax forms" value={typed.name} onChange={(name) => change({ name })} />
      <div className="pair">
        <Field label="EIN" placeholder="12-3456789" maxLength={10} value={typed.ein} onChange={(ein) => change({ ein })} />
        <Field
          label="Phone for questions"
          maxLength={40}
          hint="Printed on every form, as the IRS wants."
          value={typed.phone}
          onChange={(phone) => change({ phone })}
        />
      </div>
      <PlaceFields value={typed} onChange={change} />
      {Object.keys(typed.states).map((state) => (
        <Field
          key={state}
          label={`State ID number, ${state}`}
          maxLength={40}
          value={typed.states[state]!}
          onChange={(number) => change({ states: { ...typed.states, [state]: number } })}
        />
      ))}
      <Pick
        label="Add a state ID number"
        hint="Vendors in that state then get the state boxes and a copy for their state return."
        value=""
        onChange={(state) => state && change({ states: { ...typed.states, [state]: "" } })}
      >
        <option value="">Choose a state</option>
        {list.states
          .filter((state) => !(state in typed.states))
          .map((state) => (
            <option key={state}>{state}</option>
          ))}
      </Pick>
    </Dialog>
  );
}

/** Accounts that always go in one box, such as rent. */
function AccountsDialog({ list, onClose }: { list: List1099; onClose: () => void }) {
  const { path, basics, reload } = useLedger();
  const [chosen, setChosen] = useState(list.accounts);
  const named = (id: string) => basics.accounts.find((account) => String(account.id) === id);
  const ids = Object.keys(chosen).filter(named);
  return (
    <Dialog title="Accounts on 1099s" action="Save" onSubmit={() => post(`${path}/1099-accounts`, { accounts: chosen }).then(reload)} onClose={onClose}>
      <p className="hint">
        Bills in these accounts go in the box you choose here, whatever the vendor is usually paid for. In other accounts, costs and
        expenses follow the vendor, and things you keep or sell are left out.
      </p>
      {ids.map((id) => (
        <Pick key={id} label={`${named(id)!.number} ${named(id)!.name}`} value={chosen[id]!} onChange={(box) => setChosen((before) => ({ ...before, [id]: box }))}>
          <option value="">Follow the vendor</option>
          {Object.entries(PAID_FOR).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Pick>
      ))}
      <Pick label="Add an account" value="" onChange={(id) => id && setChosen((before) => ({ ...before, [id]: "none" }))}>
        <option value="">Choose one</option>
        {basics.accounts
          .filter((account) => account.active && !account.role && account.type !== "bank" && !(String(account.id) in chosen))
          .map((account) => (
            <option key={account.id} value={account.id}>
              {account.number} {account.name}
            </option>
          ))}
      </Pick>
    </Dialog>
  );
}

/** One vendor's 1099s of a year, with every payment behind them. */
export function Form1099View({ id, year }: { id: string; year: string }) {
  const { path, revision, reload } = useLedger();
  const may = useMay();
  const here = `${path}/1099s/${encodeURIComponent(year)}/${encodeURIComponent(id)}`;
  const { data, error } = useLoaded<Details1099>(here, revision);
  const [adding, setAdding] = useState(false);
  const [wantsNew, setWantsNew] = useState(false);
  const { error: problem, submit } = useSubmit();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const box = Object.fromEntries(data.boxes.map((one) => [one.key, one]));
  const given = Object.fromEntries(KINDS.flatMap((kind) => (data.issued[kind] ? [[kind, data.issued[kind].form]] : []))) as Partial<
    Record<FormKind, Form1099>
  >;
  const isIssued = Object.keys(given).length > 0;
  const showsNew = !isIssued || (wantsNew && data.status === "changed");
  const forms = showsNew ? data.forms : given;
  const last = KINDS.map((kind) => data.issued[kind]).find(Boolean);
  const blocked = [...data.payer_problems, ...data.problems];
  return (
    <article className={may("full", "1099s") ? "record forms-1099" : "record forms-1099 read-only"}>
      <Head
        title={
          <>
            {data.name}, {data.year} <Pill status={data.status} />
          </>
        }
        detail={last && `Issued ${stamp(last.at)} by ${last.who}.`}
      >
        <button data-writes type="button" className="button button-quiet" onClick={() => setAdding(true)}>
          Add an amount
        </button>
        {isIssued && (
          <Ask label="Take back" title={`Take back the 1099s of ${data.name}?`} action="Take back" onYes={() => post(`${here}/withdraw`).then(reload)}>
            Do this only if nobody has them yet. If the vendor or the IRS has one, issue it again instead, and it will be marked as corrected.
          </Ask>
        )}
        {isIssued && (
          <a
            className="button button-quiet with-icon"
            href={`${path}/1099-pdf?year=${data.year}&party=${data.party_id}`}
            target="_blank"
            rel="noreferrer"
          >
            <Printer size={18} aria-hidden />
            Print
          </a>
        )}
        {(data.status === "draft" || data.status === "changed") && blocked.length === 0 && (
          <Ask
            label={isIssued ? "Issue again" : "Issue"}
            title={`Issue the 1099s of ${data.name}?`}
            action="Issue"
            className="button"
            onYes={() => post(`${path}/1099s/${data.year}/issue`, { parties: [data.party_id] }).then(reload)}
          >
            {isIssued
              ? "They will be marked as corrected, because they take the place of earlier ones."
              : "This keeps them as they are now, ready to print. Nothing is sent to the vendor or to the IRS."}
            {data.warnings.length > 0 && " They will have no taxpayer number, which can lead to a penalty."}
          </Ask>
        )}
      </Head>
      <p className="error" role="alert">
        {problem}
      </p>
      <Problems title="Before they can be issued" items={data.status === "none" ? [] : blocked} />
      <Problems title="Good to know" items={data.warnings} />
      {data.status === "none" && (
        <p className="empty">
          No 1099 for {data.year}. {data.why}.
        </p>
      )}
      {data.status === "changed" && (
        <section className="scenario-bar">
          <p>Payments or details changed since these were issued.</p>
          <button type="button" className="button button-quiet" onClick={() => setWantsNew(!wantsNew)}>
            {showsNew ? "Show the issued ones" : "Show how they are now"}
          </button>
        </section>
      )}
      {KINDS.map((kind) => {
        const form = forms[kind];
        return form && <FormCard key={kind} form={form} boxes={data.boxes} corrected={!showsNew && data.issued[kind]!.corrected} />;
      })}
      <VendorTax id={data.party_id} />
      {data.entries.length > 0 && (
        <section className="plan-card">
          <h3>Added by hand</h3>
          <ul className="item-list">
            {data.entries.map((entry) => (
              <li key={entry.id}>
                <span>
                  {box[entry.box] ? `${NAMES[box[entry.box]!.form]} ${box[entry.box]!.number} ${box[entry.box]!.name}` : entry.box}
                  {entry.note && `, ${entry.note}`}
                </span>
                <span>{dollars(entry.amount)}</span>
                <button
                  data-writes
                  type="button"
                  className="text-button"
                  onClick={() => void submit(() => post(`${here}/entries/${entry.id}/delete`).then(reload))}
                >
                  Delete
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {data.by_journal > 0 && (
        <p className="hint">
          {data.by_journal === 1 ? "A journal entry names" : `${data.by_journal} journal entries name`} this vendor in {data.year}. What was
          paid that way isn't counted. Add it by hand if it should be.
        </p>
      )}
      {data.lines.length > 0 && (
        <>
          <h3>Payments in {data.year}</h3>
          <div className="table-frame list">
            <table>
              <thead>
                <tr>
                  <th scope="col">Paid</th>
                  <th scope="col">Payment</th>
                  <th scope="col">Bill</th>
                  <th scope="col">Account</th>
                  <th scope="col">Goes in</th>
                  <th className="number">Amount</th>
                </tr>
              </thead>
              <tbody>
                {data.lines.map((line, index) => (
                  <tr key={index}>
                    <td>{showDay(line.day)}</td>
                    <td>
                      <Go view="transaction" params={{ id: line.id }}>
                        {line.label}
                      </Go>
                    </td>
                    <td>
                      <Go view="transaction" params={{ id: line.bill_id }}>
                        {line.bill}
                      </Go>
                    </td>
                    <td>{line.account}</td>
                    <td>
                      {line.by_card
                        ? "Left out, paid by card"
                        : box[line.box]
                          ? `${NAMES[box[line.box]!.form]}, box ${box[line.box]!.number}`
                          : "Left out"}
                    </td>
                    <td className="number">{amount(line.amount)}</td>
                  </tr>
                ))}
                <tr className="total">
                  <td>Total</td>
                  <td />
                  <td />
                  <td />
                  <td />
                  <td className="number">{amount(data.total)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </>
      )}
      {adding && <EntryDialog here={here} boxes={data.boxes} onClose={() => setAdding(false)} />}
    </article>
  );
}

function FormCard({ form, boxes, corrected }: { form: Form1099; boxes: Box1099[]; corrected: boolean }) {
  const shown = boxes.filter((box) => box.form === form.kind && form.boxes[box.key]);
  return (
    <section className="plan-card">
      <h3>
        Form {NAMES[form.kind]} {corrected && <span className="pill">Corrected</span>}
      </h3>
      {shown.length === 0 && <p className="hint">Nothing is reported on it any more.</p>}
      <dl className="facts">
        {shown.map((box) => (
          <div key={box.key}>
            <dt>
              {box.number} {box.name}
            </dt>
            <dd>{box.kind === "check" ? "Yes" : <strong>{amount(form.boxes[box.key]!)}</strong>}</dd>
          </div>
        ))}
        {form.tip_code && (
          <div>
            <dt>{form.kind === "nec" ? "1c" : "13b"} Tipped occupation code</dt>
            <dd>{form.tip_code}</dd>
          </div>
        )}
        {form.state && (
          <div>
            <dt>State income, {form.state.state}</dt>
            <dd>{amount(form.state.income)}</dd>
          </div>
        )}
      </dl>
    </section>
  );
}

function EntryDialog({ here, boxes, onClose }: { here: string; boxes: Box1099[]; onClose: () => void }) {
  const { reload } = useLedger();
  const [typed, setTyped] = useState({ box: "", amount: "", note: "" });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  const isPart = boxes.find((box) => box.key === typed.box)?.kind === "part";
  return (
    <Dialog title="Add an amount" action="Add" onSubmit={() => post(`${here}/entries`, typed).then(reload)} onClose={onClose}>
      <Pick
        label="Box"
        hint={isPart ? "This is part of the pay in another box, so it doesn't add to that." : undefined}
        value={typed.box}
        onChange={(box) => change({ box })}
      >
        <option value="">Choose one</option>
        {KINDS.map((kind) => (
          <optgroup key={kind} label={NAMES[kind]}>
            {boxes
              .filter((box) => box.form === kind)
              .map((box) => (
                <option key={box.key} value={box.key}>
                  {box.number} {box.name}
                </option>
              ))}
          </optgroup>
        ))}
      </Pick>
      <Field
        label="Amount"
        inputMode="decimal"
        required
        hint="A minus takes away from what the payments add up to."
        value={typed.amount}
        onChange={(next) => change({ amount: next })}
      />
      <Field label="Note" value={typed.note} onChange={(note) => change({ note })} />
    </Dialog>
  );
}
