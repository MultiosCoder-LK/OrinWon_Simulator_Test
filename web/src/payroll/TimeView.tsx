import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { dollars } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { Go, usePay } from "./context";
import { WaitingCorrections } from "./Corrections";
import { ClockCard } from "./MineView";
import { Ask, CodeSelect, Downloads, EntryLink, EntryTable, hours, PeriodSelect, Problems, span, stamp } from "./Parts";
import type { Cards } from "./types";

/** Everyone's timecards for a pay period, and the export to the ledger. */
export function TimeView() {
  const { path, basics, revision, reload } = usePay();
  const view = useView();
  const [exporting, setExporting] = useState(false);
  const [made, setMade] = useState<string[]>();
  const { busy, error: problem, submit } = useSubmit();
  // The latest period that has ended is the one to finish.
  const calendar = basics.calendars.find((row) => String(row.id) === view.get("calendar")) ?? basics.calendars[0]!;
  const ended = calendar.periods.find((period) => period.last < basics.today) ?? calendar.periods[0]!;
  const first = view.get("first") || ended.first;
  const { data, error } = useLoaded<Cards>(`${path}/timecards?first=${first}&calendar=${calendar.id}`, revision);

  if (basics.is_empty) return <Welcome />;
  const codes = Object.keys(basics.codes).filter((code) => data?.rows.some((row) => row.minutes[code]));
  const waiting = data?.rows.filter((row) => row.total && !row.manager_approved && !row.problems.length).length ?? 0;
  const total = (code?: string) =>
    data?.rows.reduce((sum, row) => sum + (code ? (row.minutes[code] ?? 0) : row.total), 0) ?? 0;

  return (
    <>
      {basics.me && <ClockCard />}
      <Head title="Timecards">
        <CodeSelect
          value={calendar.id}
          onChange={(id) => {
            setMade(undefined);
            view.set({ calendar: String(id), first: "" });
          }}
        />
        <PeriodSelect
          of={calendar.periods}
          value={first}
          onChange={(next) => {
            setMade(undefined);
            view.set({ first: next });
          }}
        />
      </Head>
      {error && <p>{explain(error)}</p>}
      {data && (
        <>
          {data.export ? (
            <section className="plan-card">
              <div className="steps">
                <p>
                  <strong>Exported</strong> as <EntryLink entry={data.export.entry} /> by {data.export.who},{" "}
                  {stamp(data.export.at)}. The hours are ready for payroll.
                  {made && made.length > 0 && (
                    <span className="hint"> New accounts in the ledger: {made.join(", ")}.</span>
                  )}
                </p>
                <Downloads from="exports/file" params={{ first, calendar: String(calendar.id) }} />
                <Ask
                  label={data.corrected.length > 0 ? "Undo last correction" : "Undo export"}
                  title={data.corrected.length > 0 ? "Undo the last correction?" : "Undo this export?"}
                  action={data.corrected.length > 0 ? "Undo correction" : "Undo export"}
                  onYes={() =>
                    post(`${path}/exports/undo`, { first, calendar: calendar.id }).then(() => {
                      setMade(undefined);
                      reload();
                    })
                  }
                >
                  {data.corrected.length > 0
                    ? "This voids its journal entry. The timecards stay corrected, and the difference waits to be posted again."
                    : "This voids the journal entry and opens the timecards for changes. For a few hours that were wrong, correct the timecard instead."}
                </Ask>
                <Go tool="payroll" view="home" className="button">
                  Go to payroll
                </Go>
              </div>
              {data.corrected.map((one) => (
                <p key={one.at} className="hint">
                  Correction {one.entry ? <EntryLink entry={one.entry} /> : "without a difference in pay"} posted by {one.who},{" "}
                  {stamp(one.at)}.
                </p>
              ))}
            </section>
          ) : (
            data.rows.some((row) => row.total || row.problems.length) && (
              <>
                <Problems title="Before you can export" items={data.problems} />
                <section className="plan-card">
                  <div className="steps">
                    <p>
                      Exporting posts this period's labor to the ledger, creates the labor accounts it needs, and hands the hours to
                      payroll.
                    </p>
                    {waiting > 0 && (
                      <button data-writes
                        type="button"
                        className="button button-quiet"
                        disabled={busy}
                        onClick={() => void submit(() => post(`${path}/approve-all`, { first, calendar: calendar.id }).then(reload))}
                      >
                        Approve {waiting} timecard{waiting === 1 ? "" : "s"}
                      </button>
                    )}
                    <button data-writes type="button" className="button" disabled={data.problems.length > 0} onClick={() => setExporting(true)}>
                      Export time
                    </button>
                  </div>
                  <p className="error" role="alert">
                    {problem}
                  </p>
                </section>
              </>
            )
          )}
          {data.waiting && <WaitingCorrections waiting={data.waiting} first={first} calendar={calendar.id} onPosted={setMade} />}
          {data.rows.length === 0 ? (
            <p className="empty">
              Nobody is paid by the hour in this period. Add people in <Go tool="people" view="people">Populus</Go>.
            </p>
          ) : (
            <div className="table-frame list">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Employee</th>
                    <th scope="col">Labor account</th>
                    {codes.map((code) => (
                      <th key={code} className="number">
                        {basics.codes[code]}
                      </th>
                    ))}
                    <th className="number">Hours</th>
                    <th className="number">Cost</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.rows.map((row) => (
                    <tr key={row.id}>
                      <td>
                        <Go view="card" params={{ id: row.id, first }}>
                          {row.name}
                        </Go>
                      </td>
                      <td>{row.labor}</td>
                      {codes.map((code) => (
                        <td key={code} className="number">
                          {hours(row.minutes[code])}
                        </td>
                      ))}
                      <td className="number">{hours(row.total)}</td>
                      <td className="number">{row.amount ? dollars(row.amount) : ""}</td>
                      <td>
                        {row.problems.length > 0 ? (
                          <span className="pill pill-overdue">{row.problems[0]}</span>
                        ) : row.manager_approved ? (
                          <span className="pill pill-paid">Approved</span>
                        ) : row.total ? (
                          <span className="pill pill-partial">{row.employee_approved ? "Employee approved" : "To approve"}</span>
                        ) : (
                          <span className="hint">No time</span>
                        )}{" "}
                        {row.clocked_in && <span className="pill">Clocked in</span>}
                      </td>
                    </tr>
                  ))}
                  <tr className="total">
                    <td>Total</td>
                    <td />
                    {codes.map((code) => (
                      <td key={code} className="number">
                        {hours(total(code))}
                      </td>
                    ))}
                    <td className="number">{hours(total())}</td>
                    <td className="number">{dollars(data.rows.reduce((sum, row) => sum + Math.round(row.amount * 100), 0) / 100)}</td>
                    <td />
                  </tr>
                </tbody>
              </table>
            </div>
          )}
          {data.export && data.export.lines.length > 0 && (
            <section>
              <h3>Ledger entry</h3>
              <EntryTable lines={data.export.lines} />
            </section>
          )}
          {exporting && (
            <Dialog
              title={`Export ${span(data.period)}`}
              action="Export and post"
              wide
              onSubmit={async () => {
                const done = await post<{ accounts: string[] }>(`${path}/exports`, { first, calendar: calendar.id });
                setMade(done.accounts);
                reload();
              }}
              onClose={() => setExporting(false)}
            >
              <p>This journal entry will be posted on {showDay(data.period.last)}. Accrued wages are paid off by the pay run.</p>
              <EntryTable lines={data.preview} />
            </Dialog>
          )}
        </>
      )}
    </>
  );
}

export function Welcome() {
  const { path, reload } = usePay();
  const { busy, error, submit } = useSubmit();
  return (
    <section className="welcome">
      <div>
        <h2>There are no employees yet</h2>
        <p>
          Look around with a made-up team of five first, or start with your own labor accounts and employees. You can remove the
          example in Setup at any time.
        </p>
        <p className="error" role="alert">
          {error}
        </p>
      </div>
      <button data-writes
        type="button"
        className="button"
        disabled={busy}
        onClick={() => void submit(() => post(`${path}/example`).then(reload))}
      >
        Add example team
      </button>
      <Go tool="time" view="labor" className="button button-quiet">
        Add labor accounts
      </Go>
    </section>
  );
}
