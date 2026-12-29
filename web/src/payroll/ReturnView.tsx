import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { Book, Go, usePay } from "./context";
import { NumbersButton, useNumbers } from "./Numbers";
import { Ask, Downloads, Field, Problems } from "./Parts";
import { FiledPill } from "./QuartersView";
import type { Return941, StateReturn } from "./types";

const MONTH = new Intl.DateTimeFormat("en-US", { month: "long", timeZone: "UTC" });
const month = (number: number) => MONTH.format(new Date(Date.UTC(2000, number - 1, 1)));
const RATE = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });

/** One return of a quarter. */
export function ReturnView() {
  const { path, revision } = usePay();
  const view = useView();
  const [form, year, quarter] = [view.get("id"), view.get("year"), view.get("quarter")];
  const from = `quarters/${encodeURIComponent(year)}/${encodeURIComponent(quarter)}/${encodeURIComponent(form)}`;
  const { data, error } = useLoaded<Return941 | StateReturn>(`${path}/${from}`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <article className="record whole">
      <Head
        title={
          <>
            {data.title}, Q{data.quarter} {data.year}
            <FiledPill filed={data.filed} due={data.due} />
          </>
        }
        detail={
          <>
            <Go view="quarters" params={{ year, quarter }}>
              Quarterly taxes
            </Go>
            . {data.for}, {data.name}.
          </>
        }
      >
        {"lines" in data ? (
          data.has_pdf && (
            <>
              <a className="button button-quiet" href={`${path}/${from}/form-941.pdf`} target="_blank" rel="noreferrer">
                Form 941 (PDF)
              </a>
              {data.schedule.kind === "semiweekly" && !data.small && (
                <a className="button button-quiet" href={`${path}/${from}/schedule-b.pdf`} target="_blank" rel="noreferrer">
                  Schedule B (PDF)
                </a>
              )}
            </>
          )
        ) : (
          <Downloads from={`${from}/wages`} params={{}} withNumbers />
        )}
        <FiledButton data={data} from={from} />
      </Head>
      {data.filed?.changed && (
        <Problems
          title="The figures changed after this was filed"
          items={[
            "lines" in data
              ? "A pay run of the quarter was voided, added or finished again. Correct a filed Form 941 with Form 941-X."
              : "A pay run of the quarter was voided, added or finished again. File a corrected report with the state.",
          ]}
        />
      )}
      <Problems title="Good to know" items={data.problems} />
      {"lines" in data ? <Federal data={data} /> : <State data={data} />}
      <Ledger data={data} />
    </article>
  );
}

function FiledButton({ data, from }: { data: Return941 | StateReturn; from: string }) {
  const { path, basics, reload } = usePay();
  const [open, setOpen] = useState(false);
  const [day, setDay] = useState(basics.today);
  const [reference, setReference] = useState("");
  if (data.filed && !data.filed.changed) {
    return (
      <Ask
        label="Not filed after all"
        title="Mark this as not filed?"
        action="Not filed"
        onYes={() => post(`${path}/${from}/not-filed`).then(reload)}
      >
        This only changes the note here. A return that you sent stays filed.
      </Ask>
    );
  }
  return (
    <>
      <button data-writes type="button" className="button" onClick={() => setOpen(true)}>
        {data.filed ? "Mark correction as filed" : "Mark as filed"}
      </button>
      {open && (
        <Dialog
          title={`Mark ${data.title} as filed`}
          action="Mark as filed"
          onSubmit={() => post(`${path}/${from}/filed`, { day, reference }).then(reload)}
          onClose={() => setOpen(false)}
        >
          <p>This doesn't send anything. It keeps a copy of the figures, so that you see if they change later.</p>
          <Field label="Filed on" type="date" required value={day} onChange={setDay} />
          <Field label="Confirmation number" value={reference} onChange={setReference} />
        </Dialog>
      )}
    </>
  );
}

const LINES: [string, string][] = [
  ["2", "Wages, tips, and other compensation"],
  ["3", "Federal income tax withheld"],
];
const TWO_COLUMNS: [string, string, string][] = [
  ["5a", "Taxable Social Security wages", "12.4%"],
  ["5b", "Taxable Social Security tips", "12.4%"],
  ["5c", "Taxable Medicare wages and tips", "2.9%"],
  ["5d", "Wages and tips subject to Additional Medicare Tax", "0.9%"],
];
const AFTER: [string, string][] = [
  ["5e", "Total Social Security and Medicare taxes"],
  ["6", "Total taxes before adjustments"],
  ["7", "Adjustment for fractions of cents"],
  ["9", "Adjustment for tips and group-term life insurance"],
  ["10", "Total taxes after adjustments"],
  ["12", "Total taxes after adjustments and credits"],
];

function Federal({ data }: { data: Return941 }) {
  const { lines, balance } = data;
  return (
    <>
      <p>
        Due <strong>{showDay(data.due)}</strong>, or {showDay(data.due_if_deposited)} if you deposited all taxes of the quarter in full
        and on time. You can file it electronically through{" "}
        <a href="https://www.irs.gov/businesses/e-file-employment-tax-forms" target="_blank" rel="noreferrer">
          software or a tax professional that the IRS approved
        </a>
        , or print, sign and mail the PDF.
      </p>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Line</th>
              <th scope="col">Form 941</th>
              <th className="number">Wages</th>
              <th className="number">Amount</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>1</td>
              <td>
                Employees paid for the period with the 12th of {month(data.quarter * 3)}
              </td>
              <td />
              <td className="number">{lines["1"]}</td>
            </tr>
            {LINES.map(([line, name]) => (
              <tr key={line}>
                <td>{line}</td>
                <td>{name}</td>
                <td />
                <td className="number">{amount(lines[line]!)}</td>
              </tr>
            ))}
            {TWO_COLUMNS.map(([line, name, rate]) => (
              <tr key={line}>
                <td>{line}</td>
                <td>
                  {name} <span className="hint">× {rate}</span>
                </td>
                <td className="number">{amount(lines[`${line}.1`]!)}</td>
                <td className="number">{amount(lines[`${line}.2`]!)}</td>
              </tr>
            ))}
            {AFTER.map(([line, name]) => (
              <tr key={line} className={line === "12" ? "total" : undefined}>
                <td>{line}</td>
                <td>{name}</td>
                <td />
                <td className="number">{amount(lines[line]!)}</td>
              </tr>
            ))}
            <tr>
              <td>13</td>
              <td>
                Deposits{" "}
                <span className="hint">
                  recorded under <Go view="owed">To pay</Go>, oldest quarter first
                </span>
              </td>
              <td />
              <td className="number">{data.deposited === null ? "Enter yourself" : amount(data.deposited)}</td>
            </tr>
            {balance !== null && (
              <tr className="total">
                <td>{balance < 0 ? "15a" : "14"}</td>
                <td>{balance < 0 ? "Overpayment" : "Balance due"}</td>
                <td />
                <td className="number">{amount(Math.abs(balance))}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="hint">
        Lines 8 and 11, for sick pay that someone else paid and the research credit of small businesses, aren't tracked here and stay
        empty.
      </p>
      <h3>Tax liability, line 16</h3>
      <p>
        {data.small
          ? "The total is under $2,500 for this or the last quarter, so the first box of line 16 applies and the months don't have to be entered."
          : data.schedule.kind === "monthly"
            ? "Monthly depositors enter the tax of each month on line 16."
            : "Semiweekly depositors attach Schedule B with the tax of each pay day."}
      </p>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Pay day</th>
              <th className="number">Tax</th>
            </tr>
          </thead>
          <tbody>
            {data.months.map((one) => [
              ...data.days
                .filter((day) => Number(day.day.slice(5, 7)) === one.month)
                .map((day) => (
                  <tr key={day.day}>
                    <td>{showDay(day.day)}</td>
                    <td className="number">{amount(day.tax)}</td>
                  </tr>
                )),
              <tr key={one.month} className="total">
                <td>{month(one.month)}</td>
                <td className="number">{amount(one.tax)}</td>
              </tr>,
            ])}
          </tbody>
        </table>
      </div>
      <p className="hint">
        Federal unemployment tax of the quarter is {amount(data.futa)}. It isn't on Form 941. It goes on Form 940 once a year, and has to be
        deposited by the end of the next month once more than $500 has built up.
      </p>
      <h3>From gross pay to the wages on the form</h3>
      <div className="table-frame list">
        <table>
          <tbody>
            {data.bridge
              .filter((row) => row.total || row.amount)
              .map((row) => (
                <tr key={row.name} className={row.total ? "total" : undefined}>
                  <td>
                    {row.name}{" "}
                    {row.total && <span className={`pill ${row.matches ? "pill-paid" : "pill-overdue"}`}>{row.matches ? "Matches" : "Differs"}</span>}
                  </td>
                  <td className="number">{amount(row.amount)}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function State({ data }: { data: StateReturn }) {
  const numbers = useNumbers(data.rows.map((row) => row.employee_id));
  const { about, totals } = data;
  return (
    <>
      {about ? (
        <p>
          Due <strong>{showDay(data.due)}</strong>. File {about.report} through {about.file.replace(/^The /, "the ")} (
          <a href={about.source} target="_blank" rel="noreferrer">
            official page
          </a>
          ). {about.note}{" "}
          {data.has_income_tax &&
            (about.with_withholding
              ? "It has the withheld income tax too."
              : "Withheld income tax goes on a return of its own, as often as the state told you.")}
        </p>
      ) : (
        <p>
          Due <strong>{showDay(data.due)}</strong> in most states. The report and the date of {data.title} aren't confirmed here, so check
          them with the state. Withheld income tax can need a return of its own.
        </p>
      )}
      <p className="hint">
        These are the figures to enter. States ask for full Social Security numbers. They are masked here until you show them, and you can
        choose them for your download.
      </p>
      <div className="plan-bar">
        <NumbersButton numbers={numbers} many />
      </div>
      <div className="table-frame list wages">
        <table>
          <thead>
            <tr>
              <th scope="col">Employee</th>
              <th scope="col">Social Security</th>
              <th className="number">Hours</th>
              <th className="number">Gross pay</th>
              <th className="number">Unemployment wages</th>
              <th className="number">Over the limit</th>
              <th className="number">Taxable</th>
              {data.has_income_tax && <th className="number">Income tax wages</th>}
              {data.has_income_tax && <th className="number">Income tax</th>}
            </tr>
          </thead>
          <tbody>
            {[...data.rows, { ...totals, employee_id: 0, name: "Total", ssn: "" }].map((row) => (
              <tr key={row.employee_id} className={row.employee_id ? undefined : "total"}>
                <td>
                  {row.employee_id ? (
                    <Go view="employee" params={{ id: row.employee_id }}>
                      {row.name}
                    </Go>
                  ) : (
                    row.name
                  )}
                </td>
                <td>{numbers.of(row.employee_id, row.ssn) || (row.employee_id ? <span className="hint">Not on file</span> : "")}</td>
                <td className="number">{row.hours ? amount(row.hours) : ""}</td>
                <td className="number">{amount(row.gross)}</td>
                <td className="number">{amount(row.wages)}</td>
                <td className="number">{amount(row.excess)}</td>
                <td className="number">{amount(row.taxable)}</td>
                {data.has_income_tax && <td className="number">{amount(row.income_wages)}</td>}
                {data.has_income_tax && <td className="number">{amount(row.income_tax)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="hint">
        Unemployment wages are after health plans that are taken before tax. Some states count those too, so use gross pay there. Hours are
        those of timecards, so people with a salary have none.
      </p>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Tax</th>
              <th className="number">Wages</th>
              <th className="number">From employees</th>
              <th className="number">From the company</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>
                Unemployment
                {data.rate !== null && <span className="hint"> at {RATE.format(data.rate)}%</span>}
                {data.cap !== null && <span className="hint">, up to {amount(data.cap)} a year for each employee</span>}
              </td>
              <td className="number">{amount(totals.taxable)}</td>
              <td />
              <td className="number">
                {data.unemployment === null ? <Go view="taxes">Enter your rate</Go> : amount(data.unemployment)}
              </td>
            </tr>
            {data.has_income_tax && (
              <tr>
                <td>Income tax withheld</td>
                <td className="number">{amount(totals.income_wages)}</td>
                <td className="number">{amount(totals.income_tax)}</td>
                <td />
              </tr>
            )}
            {data.others.map((row) => (
              <tr key={row.name}>
                <td>{row.name}</td>
                <td className="number">{amount(row.wages)}</td>
                <td className="number">{row.employee ? amount(row.employee) : ""}</td>
                <td className="number">{row.employer ? amount(row.employer) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.others.length > 0 && (
        <p className="hint">
          Not all of these go on the same report. City taxes and paid leave often go to another office, or to an insurer.
        </p>
      )}
      <h3>By month</h3>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Month</th>
              <th className="number">Employees paid for the 12th</th>
              {data.has_income_tax && <th className="number">Income tax withheld</th>}
            </tr>
          </thead>
          <tbody>
            {data.months.map((one) => (
              <tr key={one.month}>
                <td>{month(one.month)}</td>
                <td className="number">{one.people}</td>
                {data.has_income_tax && <td className="number">{amount(one.income_tax)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

/** The taxes of the pay runs next to what the ledger has. */
function Ledger({ data }: { data: Return941 | StateReturn }) {
  if (data.ledger.length === 0) return null;
  const rounding = "lines" in data ? data.posted_difference : 0;
  return (
    <>
      <h3>Check against the ledger</h3>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Account</th>
              <th className="number">Pay runs</th>
              <th className="number">Posted to the ledger</th>
              <th scope="col" />
            </tr>
          </thead>
          <tbody>
            {data.ledger.map((row) => (
              <tr key={row.id}>
                <td>
                  <Book view="register" params={{ account: row.id }}>
                    {row.name}
                  </Book>
                </td>
                <td className="number">{amount(row.runs)}</td>
                <td className="number">{amount(row.ledger)}</td>
                <td>
                  <span className={`pill ${row.runs === row.ledger ? "pill-paid" : "pill-overdue"}`}>
                    {row.runs === row.ledger ? "Matches" : "Differs"}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rounding !== 0 && (
        <p className="hint">
          The return is {amount(Math.abs(rounding))} {rounding > 0 ? "more" : "less"} than these accounts, because the IRS works taxes out on
          the total and paychecks round to a cent each time.
        </p>
      )}
    </>
  );
}
