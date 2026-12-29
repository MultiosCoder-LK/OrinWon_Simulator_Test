import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { Go, usePay } from "./context";
import { Ask, Check, Field, Pick, span } from "./Parts";
import type { CalendarDetails, CalendarRow, CalendarSummary, Frequency } from "./types";

const STATUSES = { open: ["Open", ""], exported: ["Time exported", "pill-partial"], draft: ["Pay run started", "pill-draft"], final: ["Paid", "pill-final"] };

/** Every pay period code. */
export function CalendarsView() {
  const { path, revision } = usePay();
  const view = useView();
  const { data, error } = useLoaded<CalendarSummary[]>(`${path}/calendars`, revision);
  const [adding, setAdding] = useState(false);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head title="Pay periods" detail="Each code has its own pay periods and pay days. Everyone has one code at a time.">
        <button data-writes type="button" className="button" onClick={() => setAdding(true)}>
          New pay period code
        </button>
      </Head>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Code</th>
              <th scope="col">Name</th>
              <th scope="col">Paid</th>
              <th scope="col">Pay period now</th>
              <th scope="col">Next pay day</th>
              <th className="number">People</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.id} className={row.active ? undefined : "is-inactive"}>
                <td>
                  <Go view="period" params={{ id: row.id }}>
                    {row.code}
                  </Go>
                </td>
                <td>
                  {row.name}
                  {!row.active && " (inactive)"}
                </td>
                <td>{row.words}</td>
                <td>{span(row.now)}</td>
                <td>{showDay(row.next_pay_day)}</td>
                <td className="number">{row.people}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {adding && <CodeDialog onClose={() => setAdding(false)} onSaved={(id) => view.go("period", { id })} />}
    </>
  );
}

/** One code: who has it, and its pay periods of a year. */
export function CalendarView({ id }: { id: string }) {
  const { path, basics, revision, reload } = usePay();
  const view = useView();
  const year = view.get("year") || basics.today.slice(0, 4);
  const { data, error } = useLoaded<CalendarDetails>(`${path}/calendars/${encodeURIComponent(id)}?year=${year}`, revision);
  const [editing, setEditing] = useState(false);
  const [assigning, setAssigning] = useState(false);
  const [moving, setMoving] = useState<CalendarDetails["periods"][number]>();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const members = data.people.filter((person) => person.has || person.next?.code === data.code);
  const years = [-2, -1, 0, 1, 2].map((step) => String(Number(basics.today.slice(0, 4)) + step));
  return (
    <article className="record">
      <Head
        title={
          <>
            {data.code}
            {!data.active && <span className="pill">Inactive</span>}
          </>
        }
        detail={`${data.name === data.words ? "" : `${data.name}. `}${data.words}, so ${data.per_year} pay periods a year. Paid ${data.pay_delay} day${data.pay_delay === 1 ? "" : "s"} after the period ends.`}
      >
        <Ask
          label="Delete"
          title={`Delete ${data.code}?`}
          action="Delete"
          onYes={() => post(`${path}/calendars/${data.id}/delete`).then(() => {
            reload();
            view.go("periods", {}, true);
          })}
        >
          Only a code that was never used can be deleted. Make it inactive instead.
        </Ask>
        <button data-writes type="button" className="button button-quiet" onClick={() => setEditing(true)}>
          Edit
        </button>
        <button data-writes type="button" className="button" disabled={!data.active} onClick={() => setAssigning(true)}>
          Add employees
        </button>
      </Head>
      <section>
        <div className="section-head">
          <h3>Employees</h3>
        </div>
        {members.length === 0 ? (
          <p className="empty">Nobody has this code yet.</p>
        ) : (
          <div className="table-frame list">
            <table>
              <thead>
                <tr>
                  <th scope="col">Employee</th>
                  <th className="number">Number</th>
                  <th scope="col">Changes</th>
                </tr>
              </thead>
              <tbody>
                {members.map((person) => (
                  <tr key={person.id}>
                    <td>
                      <Go tool="people" view="person" params={{ id: person.id }}>
                        {person.name}
                      </Go>
                    </td>
                    <td className="number">{person.number}</td>
                    <td>{person.next && `${person.now} until then, ${person.next.code} from ${showDay(person.next.starts)}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section>
        <div className="section-head">
          <h3>Pay periods</h3>
          <Pick label="Year of the pay day" value={year} onChange={(next) => view.set({ year: next })}>
            {[...new Set([...years, year])].sort().map((one) => (
              <option key={one}>{one}</option>
            ))}
          </Pick>
        </div>
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th className="number">No.</th>
                <th scope="col">Pay period</th>
                <th scope="col">Pay day</th>
                <th scope="col">Status</th>
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {data.periods.map((period, index) => (
                <tr key={period.first}>
                  <td className="number">{index + 1}</td>
                  <td>{span(period)}</td>
                  <td>
                    {showDay(period.pay_day)}
                    {period.moved && <span className="hint"> instead of {showDay(period.usual)}</span>}
                  </td>
                  <td>
                    <span className={`pill ${STATUSES[period.status][1]}`}>{STATUSES[period.status][0]}</span>{" "}
                    {period.run && (
                      <Go tool="payroll" view="run" params={{ id: period.run.id }}>
                        {period.run.label}
                      </Go>
                    )}
                  </td>
                  <td>
                    {!period.run && (
                      <button data-writes type="button" className="text-button" onClick={() => setMoving(period)}>
                        Change pay day
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {editing && <CodeDialog row={data} used={data.used} onClose={() => setEditing(false)} />}
      {assigning && <AssignDialog code={data} onClose={() => setAssigning(false)} />}
      {moving && <PayDayDialog id={data.id} period={moving} onClose={() => setMoving(undefined)} />}
    </article>
  );
}

function CodeDialog({ row, used = false, onClose, onSaved }: { row?: CalendarRow; used?: boolean; onClose: () => void; onSaved?: (id: number) => void }) {
  const { path, basics, reload } = usePay();
  const [typed, setTyped] = useState({
    code: row?.code ?? "",
    name: row?.name ?? "",
    frequency: row?.frequency ?? ("weekly" as Frequency),
    anchor: row?.anchor ?? basics.calendars[0]!.anchor,
    pay_delay: String(row?.pay_delay ?? basics.calendars[0]!.pay_delay),
    active: row?.active ?? true,
  });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  const counted = typed.frequency === "weekly" || typed.frequency === "biweekly";
  return (
    <Dialog
      title={row ? `Edit ${row.code}` : "New pay period code"}
      action="Save"
      onSubmit={async () => {
        const { id } = await post<{ id: number }>(`${path}/calendars${row ? `/${row.id}` : ""}`, { ...typed, pay_delay: Number(typed.pay_delay) });
        reload();
        onSaved?.(id);
      }}
      onClose={onClose}
    >
      <div className="pair">
        <Field label="Code" required autoFocus maxLength={10} placeholder="WEEKLY" value={typed.code} onChange={(code) => change({ code: code.toUpperCase() })} />
        <Field label="Name" required maxLength={60} placeholder="Field crew, every week" value={typed.name} onChange={(name) => change({ name })} />
      </div>
      <Pick
        label="People are paid"
        disabled={used}
        hint={used ? "Fixed, because this code has pay runs or exported time." : undefined}
        value={typed.frequency}
        onChange={(frequency) => change({ frequency: frequency as Frequency })}
      >
        <option value="weekly">Every week</option>
        <option value="biweekly">Every two weeks</option>
        <option value="semimonthly">Twice a month, on the 15th and the last day</option>
        <option value="monthly">Every month</option>
      </Pick>
      {counted && (
        <Field
          label="A day that a period starts on"
          type="date"
          required
          disabled={used}
          value={typed.anchor}
          onChange={(anchor) => change({ anchor })}
        />
      )}
      <Field
        label="Days from the end to pay day"
        type="number"
        min={0}
        max={30}
        required
        value={typed.pay_delay}
        onChange={(pay_delay) => change({ pay_delay })}
      />
      {row && <Check label="Can be given to employees" checked={typed.active} onChange={(active) => change({ active })} />}
    </Dialog>
  );
}

function AssignDialog({ code, onClose }: { code: CalendarDetails; onClose: () => void }) {
  const { path, reload } = usePay();
  const [chosen, setChosen] = useState<number[]>([]);
  const [starts, setStarts] = useState("");
  const others = code.people.filter((person) => person.now !== code.code && person.next?.code !== code.code);
  return (
    <Dialog
      title={`Add employees to ${code.code}`}
      action="Save"
      wide
      ready={chosen.length > 0}
      onSubmit={() => post(`${path}/calendars/${code.id}/people`, { employees: chosen, starts: starts || null }).then(reload)}
      onClose={onClose}
    >
      {others.length === 0 ? (
        <p>Everyone has this code already.</p>
      ) : (
        <>
          <Field
            label="From"
            type="date"
            hint={`Empty means the first ${code.code} pay period that nobody was paid for yet. A date has to be the start of a pay period.`}
            value={starts}
            onChange={setStarts}
          />
          <fieldset className="edit-rows">
            <legend>Employees</legend>
            <Check
              label="Everyone below"
              checked={chosen.length === others.length}
              onChange={(on) => setChosen(on ? others.map((person) => person.id) : [])}
            />
            {others.map((person) => (
              <Check
                key={person.id}
                label={`${person.name}, ${person.now} now${starts ? "" : `, changes on ${showDay(person.from)}`}`}
                checked={chosen.includes(person.id)}
                onChange={(on) => setChosen(on ? [...chosen, person.id] : chosen.filter((id) => id !== person.id))}
              />
            ))}
          </fieldset>
        </>
      )}
    </Dialog>
  );
}

function PayDayDialog({ id, period, onClose }: { id: number; period: CalendarDetails["periods"][number]; onClose: () => void }) {
  const { path, reload } = usePay();
  const [day, setDay] = useState(period.pay_day);
  return (
    <Dialog
      title={`Pay day for ${span(period)}`}
      action="Save"
      onSubmit={() => post(`${path}/calendars/${id}/pay-day`, { first: period.first, pay_day: day || null }).then(reload)}
      onClose={onClose}
    >
      <Field label="Pay day" type="date" hint={`Empty puts it back to ${showDay(period.usual)}.`} value={day} onChange={setDay} />
    </Dialog>
  );
}
