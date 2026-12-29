import { Plus, X } from "lucide-react";
import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount, plain } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useRights } from "../rights";
import { Go, placeOf, usePay } from "./context";
import { Ask, Check, Downloads, Field, Pick, stamp } from "./Parts";
import type { LeaveMethod, LeaveOverview, LeaveType, Note, PersonLeave } from "./types";

/** The kinds of leave, which admins decide, and everyone's balances. */
export function LeaveView() {
  const { path, revision, reload } = usePay();
  const { data, error } = useLoaded<LeaveOverview>(`${path}/leave`, revision);
  const [editing, setEditing] = useState<LeaveType | "new">();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const columns = data.types.filter((type) => data.people.some((person) => person.balances.some((row) => row.code === type.code)));
  return (
    <>
      <Head title="Leave balances" detail="In hours, as of today. Choose someone to see how a balance came about or to adjust it.">
        <Downloads from="leave/file" params={{}} />
      </Head>
      {columns.length === 0 ? (
        <p className="empty">No balances yet. Choose Edit next to a leave type below, and say how it is earned.</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Employee</th>
                {columns.map((type) => (
                  <th key={type.code} className="number">
                    {type.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.people.map((person) => (
                <tr key={person.id}>
                  <td>
                    <Go view="leave-person" params={{ id: person.id }}>
                      {person.name}
                    </Go>
                  </td>
                  {columns.map((type) => {
                    const row = person.balances.find((each) => each.code === type.code);
                    return (
                      <td key={type.code} className="number">
                        {row ? <span className={row.balance < 0 ? "worse" : undefined}>{amount(row.balance)}</span> : "–"}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Head title="Leave types" detail="What can be chosen on a timecard, and how it is earned.">
        <button data-writes type="button" className="button" onClick={() => setEditing("new")}>
          New leave type
        </button>
      </Head>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col">Pay</th>
              <th scope="col">Earned</th>
              <th scope="col" />
            </tr>
          </thead>
          <tbody>
            {data.types.map((type) => (
              <tr key={type.code} className={type.active ? undefined : "is-inactive"}>
                <td>
                  {type.name}
                  {!type.active && " (inactive)"}
                </td>
                <td>{type.paid ? "Paid" : "Unpaid"}</td>
                <td className="wrap about">{type.summary}</td>
                <td>
                  <div className="item-actions">
                    <button data-writes type="button" className="text-button" onClick={() => setEditing(type)}>
                      Edit
                    </button>
                    {!type.is_used && (
                      <Ask
                        label="Delete"
                        title={`Delete ${type.name}?`}
                        action="Delete"
                        className="text-button"
                        onYes={() => post(`${path}/leave/types/${type.code}/delete`).then(reload)}
                      >
                        Nobody has it on a timecard yet.
                      </Ask>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Notes title="Changes to leave types" notes={data.notes} />
      {editing && <TypeDialog type={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

export function Notes({ title, notes }: { title: string; notes: Note[] }) {
  if (notes.length === 0) return null;
  return (
    <details>
      <summary>{title}</summary>
      <ul className="notes">
        {notes.map((note, index) => (
          <li key={index}>
            {note.action}{" "}
            <span className="hint">
              by {note.who}, {stamp(note.at)}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}

const METHODS: Record<LeaveMethod | "off", string> = {
  hours: "For hours worked",
  period: "The same each pay period",
  year: "All at once, each year",
  none: "Only what an admin adds",
  off: "Don't keep a balance",
};

function TypeDialog({ type, onClose }: { type?: LeaveType; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const rule = type?.rules[0];
  const [typed, setTyped] = useState({ name: type?.name ?? "", paid: type?.paid ?? true, active: type?.active ?? true });
  const [rules, setRules] = useState({
    method: (rule?.method ?? (type ? "off" : "period")) as LeaveMethod | "off",
    starts: rule && rule.starts > basics.today ? rule.starts : basics.today,
    hours: plain(rule?.hours ?? 0),
    per_hours: String(rule?.per_hours ?? 30),
    steps: (rule?.steps ?? []).map(([months, hours]) => ({ months: String(months), hours: String(hours) })),
    most: plain(rule?.most ?? 0),
    carry: rule?.carry == null ? "" : String(rule.carry),
    year_from: rule?.year_from ?? "calendar",
    prorate: rule?.prorate ?? false,
    wait_days: String(rule?.wait_days ?? 0),
    below: rule?.below ?? false,
  });
  const change = (changes: Partial<typeof rules>) => setRules((before) => ({ ...before, ...changes }));
  const { method } = rules;
  const kept = method !== "off";
  const earned = kept && method !== "none";
  const per = { hours: "Hours earned", period: "Hours per pay period", year: "Hours per year", none: "", off: "" }[method];
  return (
    <Dialog
      title={type ? `Edit ${type.name}` : "New leave type"}
      action="Save"
      wide
      onSubmit={() =>
        post(`${path}/leave/types${type ? `/${type.code}` : ""}`, {
          ...typed,
          rule: kept
            ? {
                ...rules,
                per_hours: rules.per_hours || "0",
                wait_days: Number(rules.wait_days || 0),
                steps: rules.steps
                  .filter((step) => step.months || step.hours)
                  .map((step) => ({ months: Number(step.months), hours: step.hours }))
                  .sort((one, two) => one.months - two.months),
              }
            : null,
        }).then(reload)
      }
      onClose={onClose}
    >
      <Field
        label="Name"
        required
        autoFocus
        maxLength={30}
        placeholder="Parental leave"
        value={typed.name}
        onChange={(name) => setTyped({ ...typed, name })}
      />
      <Check
        label="Paid. Its hours go to payroll at the usual rate"
        checked={typed.paid}
        onChange={(paid) => setTyped({ ...typed, paid })}
      />
      {type && (
        <Check label="Can be chosen on timecards" checked={typed.active} onChange={(active) => setTyped({ ...typed, active })} />
      )}
      <Pick label="How it is earned" value={method} onChange={(next) => change({ method: next as typeof method })}>
        {Object.entries(METHODS).map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
      </Pick>
      {earned && (
        <div className="pair">
          <Field label={per} required inputMode="decimal" value={rules.hours} onChange={(hours) => change({ hours })} />
          {method === "hours" && (
            <Field
              label="For every hours worked"
              required
              inputMode="decimal"
              value={rules.per_hours}
              onChange={(per_hours) => change({ per_hours })}
            />
          )}
        </div>
      )}
      {earned && (
        <fieldset className="edit-rows">
          <legend>More after months of work, counted from the hire date</legend>
          {rules.steps.map((step, index) => {
            const set = (changes: Partial<typeof step>) =>
              change({ steps: rules.steps.map((each, place) => (place === index ? { ...each, ...changes } : each)) });
            return (
              <div key={index} className="day-row day-off">
                <Field
                  label="After months"
                  type="number"
                  min={1}
                  max={720}
                  required
                  hint={Number(step.months) >= 12 ? inYears(Number(step.months)) : undefined}
                  value={step.months}
                  onChange={(months) => set({ months })}
                />
                <Field label={per} required inputMode="decimal" value={step.hours} onChange={(hours) => set({ hours })} />
                <button
                  type="button"
                  className="icon-button"
                  aria-label="Remove this step"
                  onClick={() => change({ steps: rules.steps.filter((_, place) => place !== index) })}
                >
                  <X size={18} aria-hidden />
                </button>
              </div>
            );
          })}
          <button
            type="button"
            className="button button-quiet with-icon"
            onClick={() => change({ steps: [...rules.steps, { months: "", hours: "" }] })}
          >
            <Plus size={18} aria-hidden />
            Months of work
          </button>
        </fieldset>
      )}
      {kept && (
        <>
          <div className="pair">
            <Field
              label="Highest balance, in hours"
              inputMode="decimal"
              hint="Earning stops there. Empty means no limit."
              value={rules.most}
              onChange={(most) => change({ most })}
            />
            <Field
              label="Most that carries over, in hours"
              inputMode="decimal"
              hint="Into the next leave year. Empty means everything, 0 means nothing."
              value={rules.carry}
              onChange={(carry) => change({ carry })}
            />
          </div>
          <div className="pair">
            <Pick
              label="A leave year starts"
              value={rules.year_from}
              onChange={(year_from) => change({ year_from: year_from as typeof rules.year_from })}
            >
              <option value="calendar">On January 1</option>
              <option value="hired">On the day someone was hired</option>
            </Pick>
            <Field
              label="Days from hire until it can be taken"
              type="number"
              min={0}
              max={365}
              value={rules.wait_days}
              onChange={(wait_days) => change({ wait_days })}
            />
          </div>
          {method === "year" && (
            <Check
              label="Someone who starts during a leave year gets only the part that is left of it"
              checked={rules.prorate}
              onChange={(prorate) => change({ prorate })}
            />
          )}
          <Check label="The balance can go below zero" checked={rules.below} onChange={(below) => change({ below })} />
          <Field
            label="These rules apply from"
            type="date"
            required
            hint={
              rule
                ? `The rules now started on ${showDay(rule.starts)}. What was earned before the day you choose stays. Choose ${showDay(rule.starts)} to correct them instead.`
                : "Hours worked and leave taken from this day on count. Choose an earlier day to include them."
            }
            value={rules.starts}
            onChange={(starts) => change({ starts })}
          />
        </>
      )}
      <p className="hint">
        Many states and cities require paid sick leave, such as 1 hour for every 30 worked. Check the rules where your people work.
      </p>
    </Dialog>
  );
}

/** Months as people say them, such as 5 years 3 months. */
export function inYears(months: number): string {
  const [years, rest] = [Math.floor(months / 12), months % 12];
  const count = (number: number, word: string) => `${number} ${word}${number === 1 ? "" : "s"}`;
  return [years > 0 && count(years, "year"), (rest > 0 || years === 0) && count(rest, "month")].filter(Boolean).join(" ");
}

const KINDS = { lost: "Not carried over", granted: "Granted", adjusted: "Adjusted", taken: "Taken", earned: "Earned" };

/** How each balance of someone came about, line by line. */
export function Histories({ data }: { data: PersonLeave }) {
  const [code, setCode] = useState(data.balances[0]?.code);
  const chosen = data.balances.find((row) => row.code === code) ?? data.balances[0];
  if (!chosen) return null;
  return (
    <>
      <div className="leave-tiles">
        {data.balances.map((row) => (
          <button
            key={row.code}
            type="button"
            className="leave-tile"
            aria-pressed={row === chosen}
            onClick={() => setCode(row.code)}
          >
            <span>{row.name}</span>
            <strong className={row.balance < 0 ? "worse" : undefined}>{amount(row.balance)} h</strong>
            {row.planned > 0 && <span className="hint">{amount(row.planned)} h entered for later</span>}
            {row.usable_from && <span className="hint">From {showDay(row.usable_from)}</span>}
          </button>
        ))}
      </div>
      <section>
        <h3>{chosen.name}</h3>
        <p>
          {chosen.rate && (
            <>
              Now earns <strong>{chosen.rate}</strong>, after {data.months} months of work since {showDay(data.employee.hired)}.{" "}
            </>
          )}
          {chosen.next && `Goes up to ${amount(chosen.next.hours)} h on ${showDay(chosen.next.day)}, after ${chosen.next.months} months.`}
        </p>
        <p className="hint">{chosen.words}.</p>
        {chosen.events.length === 0 ? (
          <p className="empty">Nothing earned or taken yet.</p>
        ) : (
          <div className="table-frame list leave-history">
            <table>
              <thead>
                <tr>
                  <th scope="col">Day</th>
                  <th scope="col">What</th>
                  <th className="number">Hours</th>
                  <th className="number">Balance</th>
                  <th scope="col">Why</th>
                </tr>
              </thead>
              <tbody>
                {chosen.events.map((event, index) => (
                  <tr key={index}>
                    <td>{showDay(event.day)}</td>
                    <td>{KINDS[event.kind]}</td>
                    <td className="number">{amount(event.hours)}</td>
                    <td className="number">{amount(event.balance)}</td>
                    <td className="wrap about">
                      {event.note}
                      {event.who && <span className="hint"> by {event.who}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

/** One employee's leave, which admins adjust. */
export function LeavePersonView({ id }: { id: string }) {
  const { path, revision, reload } = usePay();
  const { may } = useRights();
  const { data, error } = useLoaded<PersonLeave>(`${path}/leave/people/${encodeURIComponent(id)}`, revision);
  const [adjusting, setAdjusting] = useState(false);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <article className="record">
      <Head
        title={`Leave of ${data.employee.name}`}
        detail={
          <Go tool="people" view="person" params={{ id }}>
            Employee {data.employee.number}
          </Go>
        }
      >
        <Go view="card" params={{ id }} className="button button-quiet">
          Timecard
        </Go>
        <button data-writes type="button" className="button" disabled={data.balances.length === 0} onClick={() => setAdjusting(true)}>
          Adjust balance
        </button>
      </Head>
      {data.balances.length === 0 && (
        <p className="empty">
          No balances yet. Say how leave is earned under <Go view="leave">Leave</Go>.
        </p>
      )}
      <Histories data={data} />
      <section className="plan-card">
        <h3>What they get</h3>
        <fieldset className="plain" disabled={!may("full", placeOf("time", "leave"))}>
        {data.types.map((type) => (
          <Check
            key={type.code}
            label={type.name}
            checked={type.gets}
            onChange={(gets) => void post(`${path}/leave/people/${id}/types`, { code: type.code, gets }).then(reload)}
          />
        ))}
        </fieldset>
      </section>
      <Notes title="Changes" notes={data.notes} />
      {adjusting && <AdjustDialog data={data} onClose={() => setAdjusting(false)} />}
    </article>
  );
}

export function AdjustDialog({ data, onClose }: { data: PersonLeave; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const [typed, setTyped] = useState({ code: data.balances[0]!.code, how: "set", hours: "", day: basics.today, reason: "" });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  const now = data.balances.find((row) => row.code === typed.code)!;
  return (
    <Dialog
      title={`Adjust leave of ${data.employee.name}`}
      action="Adjust"
      onSubmit={() => post(`${path}/leave/people/${data.employee.id}/adjust`, typed).then(reload)}
      onClose={onClose}
    >
      <Pick label="Leave" hint={`${amount(now.balance)} h today`} value={typed.code} onChange={(code) => change({ code })}>
        {data.balances.map((row) => (
          <option key={row.code} value={row.code}>
            {row.name}
          </option>
        ))}
      </Pick>
      <div className="pair">
        <Pick label="Do what" value={typed.how} onChange={(how) => change({ how })}>
          <option value="set">Set the balance to</option>
          <option value="add">Add</option>
          <option value="take">Take off</option>
        </Pick>
        <Field label="Hours" required inputMode="decimal" value={typed.hours} onChange={(hours) => change({ hours })} />
      </div>
      <Field label="On" type="date" required max={basics.today} value={typed.day} onChange={(day) => change({ day })} />
      <Field
        label="Reason"
        required
        maxLength={200}
        placeholder="Balance from the old system"
        value={typed.reason}
        onChange={(reason) => change({ reason })}
      />
      <p className="hint">Leave that was taken goes on the timecard instead. An adjustment stays in the history. Another one puts a mistake right.</p>
    </Dialog>
  );
}

/** Someone's own balances and how they came about. */
export function MyLeave() {
  const { path, revision } = usePay();
  const { data } = useLoaded<PersonLeave>(`${path}/me/leave`, revision);
  if (!data?.balances.length) return null;
  return (
    <section className="record">
      <Head title="My leave" detail="As of today." />
      <Histories data={data} />
    </section>
  );
}
