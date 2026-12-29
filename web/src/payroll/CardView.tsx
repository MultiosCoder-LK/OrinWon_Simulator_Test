import { Plus, X } from "lucide-react";
import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { Go, usePay } from "./context";
import { ChangeList, PaidAndCorrected } from "./Corrections";
import { LeaveTable, leftOf } from "./LeaveTable";
import { Check, clock, Field, hours, hoursIn, LaborOptions, PeriodSelect, Pick, Problems, stamp, weekday } from "./Parts";
import type { CardDay, Timecard } from "./types";

/** One employee's timecard, which admins correct and approve. */
export function CardView({ id }: { id: string }) {
  const { path, basics, revision, reload } = usePay();
  const view = useView();
  const first = view.get("first") || (basics.employees.find((row) => String(row.id) === id)?.first ?? basics.periods.find((period) => period.first <= basics.today)!.first);
  const { data: card, error } = useLoaded<Timecard>(`${path}/timecards/${encodeURIComponent(id)}?first=${first}`, revision);
  const [editing, setEditing] = useState<CardDay>();
  const { busy, error: problem, submit } = useSubmit();
  if (error) return <p>{explain(error)}</p>;
  if (!card) return null;
  const { manager, employee } = card.approvals;
  return (
    <article className="record">
      <Head
        title={
          <>
            {card.employee.name}
            {manager && <span className="pill pill-paid">Approved</span>}
            {card.exported && <span className="pill">Exported</span>}
          </>
        }
        detail={
          <>
            <Go view="employee" params={{ id }}>
              Employee {card.employee.number}
            </Go>
            {card.salaried && ". Has a salary, so only leave goes here"}
            {manager && `. Approved by ${manager.who}, ${stamp(manager.at)}`}
            {employee && `. Approved by the employee, ${stamp(employee.at)}`}
          </>
        }
      >
        <PeriodSelect of={card.periods} value={first} onChange={(next) => view.set({ first: next })} />
        {(!card.exported || card.correction?.open) && (
          <button data-writes
            type="button"
            className={manager ? "button button-quiet" : "button"}
            disabled={busy || card.problems.length > 0}
            onClick={() => void submit(() => post(`${path}/timecards/${id}/approve`, { first, approved: !manager }).then(reload))}
          >
            {manager ? "Take back approval" : "Approve"}
          </button>
        )}
      </Head>
      <p className="error" role="alert">
        {problem}
      </p>
      <Problems title="To correct" items={card.problems} />
      {card.exported && (
        <p className="hint">
          This time is exported. You can still correct a day. What was exported and paid stays as it is, and payroll picks up only the
          difference.
        </p>
      )}
      <CardTables card={card} onEdit={setEditing} />
      {card.correction && (
        <section className="paid-and-corrected">
          <h3>Paid and corrected</h3>
          <PaidAndCorrected rows={card.correction.rows} />
          {card.correction.open && (
            <p>
              The last change isn't posted yet. Approve the timecard, and then post the correction under{" "}
              <Go view="home" params={{ first, calendar: card.calendar }}>
                Timecards
              </Go>
              .
            </p>
          )}
          <h3>Corrections</h3>
          <ChangeList changes={card.correction.changes} />
        </section>
      )}
      {card.notes.length > 0 && (
        <details>
          <summary>History</summary>
          <ul className="notes">
            {card.notes.map((note, index) => (
              <li key={index}>
                {note.action} <span className="hint">by {note.who}, {stamp(note.at)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {editing && <DayDialog card={card} day={editing} onClose={() => setEditing(undefined)} />}
    </article>
  );
}

/** The days of a timecard, and what they add up to. */
export function CardTables({ card, onEdit }: { card: Timecard; onEdit?: (day: CardDay) => void }) {
  const { basics } = usePay();
  const labor = new Map(basics.labor.map((item) => [item.id, item.name]));
  const codes = Object.keys(basics.codes).filter((code) => card.days.some((day) => day.minutes[code]));
  return (
    <>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Day</th>
              <th scope="col">In and out</th>
              {codes.map((code) => (
                <th key={code} className="number">
                  {basics.codes[code]}
                </th>
              ))}
              <th className="number">Hours</th>
              {onEdit && <th scope="col" />}
            </tr>
          </thead>
          <tbody>
            {card.days.map((day) => {
              const date = new Date(`${day.day}T00:00:00Z`).getUTCDay();
              return (
                <tr key={day.day} className={date === 0 || date === 6 ? "weekend" : undefined}>
                  <td>{weekday(day.day)}</td>
                  <td className="about">
                    {day.shifts.map((shift, index) => (
                      <div key={index}>
                        {clock(shift.starts)} – {shift.stops ? clock(shift.stops) : <strong className="worse">?</strong>}{" "}
                        <span className="pill">{labor.get(shift.labor_id)}</span>
                        {shift.paid_types.map((name) => (
                          <span key={name} className="pill pill-type">
                            {name}
                          </span>
                        ))}
                      </div>
                    ))}
                    {day.time_off.map((entry, index) => (
                      <div key={index}>{basics.codes[entry.code]}</div>
                    ))}
                  </td>
                  {codes.map((code) => (
                    <td key={code} className="number">
                      {hours(day.minutes[code])}
                    </td>
                  ))}
                  <td className="number">{hours(day.total)}</td>
                  {onEdit && (
                    <td className="number">
                      {day.works && (
                        <button data-writes type="button" className="text-button" onClick={() => onEdit(day)}>
                          {card.exported ? "Correct" : "Edit"}
                          <span className="visually-hidden"> {weekday(day.day)}</span>
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              );
            })}
            <tr className="total">
              <td>Total</td>
              <td />
              {codes.map((code) => (
                <td key={code} className="number">
                  {hours(card.days.reduce((sum, day) => sum + (day.minutes[code] ?? 0), 0))}
                </td>
              ))}
              <td className="number">{hours(card.days.reduce((sum, day) => sum + day.total, 0))}</td>
              {onEdit && <td />}
            </tr>
          </tbody>
        </table>
      </div>
      {codes.some((code) => code.startsWith("+")) && (
        <p className="hint">Added pay, such as {basics.codes[codes.find((code) => code.startsWith("+"))!]}, is for hours that are in another column too.</p>
      )}
      <LeaveTable rows={card.leave} period={card.period} />
      {card.lines.length > 0 && (
        <section>
          <h3>By labor account</h3>
          <div className="table-frame list">
            <table>
              <thead>
                <tr>
                  <th scope="col">Labor account</th>
                  <th scope="col">Kind of pay</th>
                  <th className="number">Hours</th>
                  <th className="number">Hourly pay</th>
                  <th className="number">Amount</th>
                </tr>
              </thead>
              <tbody>
                {card.lines.map((line, index) => (
                  <tr key={index}>
                    <td>{labor.get(line.labor_id)}</td>
                    <td>{basics.codes[line.code]}</td>
                    <td className="number">{hours(line.minutes)}</td>
                    <td className="number">{line.rate ? amount(line.rate) : ""}</td>
                    <td className="number">{amount(line.amount)}</td>
                  </tr>
                ))}
                <tr className="total">
                  <td>Total</td>
                  <td />
                  <td className="number">{hours(hoursIn(card.lines, (line) => line.minutes))}</td>
                  <td />
                  <td className="number">{amount(card.lines.reduce((sum, line) => sum + Math.round(line.amount * 100), 0) / 100)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}

function DayDialog({ card, day, onClose }: { card: Timecard; day: CardDay; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const usual = card.labor_id;
  const [shifts, setShifts] = useState(
    day.shifts.length || day.time_off.length
      ? day.shifts.map(({ labor_id, starts, stops, types }) => ({ labor_id, starts, stops, types }))
      : card.salaried
        ? []
        : [{ labor_id: usual, starts: "", stops: "", types: [] as number[] }],
  );
  const [reason, setReason] = useState("");
  const isNew = !day.shifts.length && !day.time_off.length;
  const [off, setOff] = useState(
    card.salaried && isNew && basics.time_off.length > 0
      ? [{ code: basics.time_off[0]!, hours: "" }]
      : day.time_off.map(({ code, minutes }) => ({ code, hours: hours(minutes) })),
  );
  // One that is inactive by now can stay where it is.
  const kinds = [...new Set([...basics.time_off, ...day.time_off.map((entry) => entry.code)])];
  const change = <T,>(list: T[], place: number, next: Partial<T>) =>
    list.map((item, index) => (index === place ? { ...item, ...next } : item));
  return (
    <Dialog
      title={`${card.employee.name}, ${weekday(day.day)}`}
      action="Save"
      wide
      onSubmit={() =>
        post(`${path}/timecards/${card.employee.id}/day`, {
          day: day.day,
          shifts: shifts.filter((shift) => shift.starts || shift.stops),
          time_off: off.filter((entry) => entry.hours),
          reason,
        }).then(reload)
      }
      onClose={onClose}
    >
      <div>
        {shifts.map((shift, index) => (
          <div key={index} className="day-row">
            <Field
              label="In"
              type="time"
              value={shift.starts}
              onChange={(starts) => setShifts(change(shifts, index, { starts }))}
            />
            <Field label="Out" type="time" value={shift.stops} onChange={(stops) => setShifts(change(shifts, index, { stops }))} />
            <Pick
              label="Labor account"
              value={shift.labor_id}
              onChange={(labor) => setShifts(change(shifts, index, { labor_id: Number(labor) }))}
            >
              <LaborOptions chosen={shift.labor_id} />
            </Pick>
            <button
              type="button"
              className="icon-button"
              aria-label="Remove this shift"
              onClick={() => setShifts(shifts.filter((_, place) => place !== index))}
            >
              <X size={18} aria-hidden />
            </button>
            {day.to_choose.length > 0 && (
              <div className="check-row">
                {day.to_choose.map((type) => (
                  <Check
                    key={type.id}
                    label={type.name}
                    checked={shift.types.includes(type.id)}
                    onChange={(on) =>
                      setShifts(
                        change(shifts, index, { types: on ? [...shift.types, type.id] : shift.types.filter((id) => id !== type.id) }),
                      )
                    }
                  />
                ))}
              </div>
            )}
          </div>
        ))}
        {off.map((entry, index) => (
          <div key={index} className="day-row day-off">
            <Pick
              label="Leave"
              hint={leftOf(card.leave, entry.code)}
              value={entry.code}
              onChange={(code) => setOff(change(off, index, { code }))}
            >
              {kinds.map((code) => (
                <option key={code} value={code}>
                  {basics.codes[code]}
                </option>
              ))}
            </Pick>
            <Field
              label="Hours"
              inputMode="decimal"
              value={entry.hours}
              onChange={(typed) => setOff(change(off, index, { hours: typed }))}
            />
            <button
              type="button"
              className="icon-button"
              aria-label="Remove this leave"
              onClick={() => setOff(off.filter((_, place) => place !== index))}
            >
              <X size={18} aria-hidden />
            </button>
          </div>
        ))}
      </div>
      <div className="plan-bar">
        {!card.salaried && (
          <button
            type="button"
            className="button button-quiet with-icon"
            onClick={() => setShifts([...shifts, { labor_id: shifts.at(-1)?.labor_id ?? usual, starts: "", stops: "", types: [] }])}
          >
            <Plus size={18} aria-hidden />
            Shift
          </button>
        )}
        <button
          type="button"
          className="button button-quiet with-icon"
          disabled={basics.time_off.length === 0}
          onClick={() => setOff([...off, { code: basics.time_off[0]!, hours: "8" }])}
        >
          <Plus size={18} aria-hidden />
          Leave
        </button>
      </div>
      {card.exported && (
        <Field label="Reason for the correction" required value={reason} placeholder="Forgot to punch out" onChange={setReason} />
      )}
      {!card.salaried && <p className="hint">For an unpaid meal, enter the time before and after it as two shifts.</p>}
    </Dialog>
  );
}
