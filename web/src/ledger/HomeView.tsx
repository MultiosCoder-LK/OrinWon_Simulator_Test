import { AlertCircle, CalendarCheck, Clock } from "lucide-react";
import { Select } from "../budget/Controls";
import { MonthChart } from "../budget/MonthChart";
import { explain, post } from "../api";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { amount, dollars, share } from "./amounts";
import { Go, useLedger, useMay, useView } from "./context";
import { period, PERIODS, showMonth, type PeriodName } from "./days";
import { TransactionTable } from "./ListView";
import { Head } from "./Parts";
import type { Home } from "./types";

const CHOICES: PeriodName[] = ["month", "last-month", "quarter", "last-quarter", "to-date", "last-year"];

/** Key numbers, what needs attention, and what happened last. Every number opens what is behind it. */
export function HomeView() {
  const { path, basics, revision } = useLedger();
  const view = useView();
  const may = useMay();
  const chosen = view.get("period") as PeriodName;
  const name = CHOICES.includes(chosen) ? chosen : "month";
  const { first, last } = period(name, basics.today, basics.settings.fiscal_month);
  const { data, error } = useLoaded<Home>(`${path}/home?first=${first}&last=${last}`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;

  return (
    <>
      {basics.is_empty && may("full", "journal") && <Welcome />}
      <div className="view-head">
        <h2>Overview</h2>
        <Select label="Period" value={name} onChange={(next) => view.set({ period: next })}>
          {CHOICES.map((key) => (
            <option key={key} value={key}>
              {PERIODS[key]}
            </option>
          ))}
        </Select>
      </div>
      <dl className="tiles">
        {data.kpis.map((kpi) => (
          <div key={kpi.key} className="tile">
            <dt>{kpi.name}</dt>
            <dd>
              <Go view="report" params={{ name: "income", first, last }}>
                {dollars(kpi.value)}
              </Go>
            </dd>
            <Change {...kpi} than={data.compared_with} />
          </div>
        ))}
        <Balance name="Cash in bank" value={data.cash} view="report" params={{ name: "balance" }} />
        <Balance name="Customers owe you" value={data.receivable} view="report" params={{ name: "receivable" }} />
        <Balance name="You owe vendors" value={data.payable} view="report" params={{ name: "payable" }} />
      </dl>
      <div className="portlets">
        <section className="plan-card portlet-wide">
          <h3>Income and costs, last 12 months</h3>
          <MonthChart
            row={{ name: "Income and costs", format: "money", monthly: [data.trend.income, data.trend.costs] }}
            names={["Income", "Costs and expenses"]}
            months={data.trend.months.map(showMonth)}
          />
        </section>
        <section className="plan-card">
          <h3>Reminders</h3>
          <Reminders items={data.reminders} />
        </section>
        <section className="plan-card">
          <h3>Bank and card balances</h3>
          <ul className="portlet-list">
            {data.banks.map((bank) => (
              <li key={bank.id}>
                <Go view="register" params={{ account: bank.id }}>
                  {bank.name}
                </Go>
                <span>{amount(bank.balance)}</span>
              </li>
            ))}
          </ul>
        </section>
        <section className="plan-card">
          <h3>Largest costs, {PERIODS[name].toLowerCase()}</h3>
          {data.largest.length === 0 && <p className="hint">No costs in this period.</p>}
          <ul className="portlet-list">
            {data.largest.map((cost) => (
              <li key={cost.id} className="with-bar">
                <Go view="register" params={{ account: cost.id, first, last }}>
                  {cost.name}
                </Go>
                <span>{amount(cost.amount)}</span>
                <span className="bar" style={{ width: `${(cost.amount / data.largest[0]!.amount) * 100}%` }} />
              </li>
            ))}
          </ul>
        </section>
      </div>
      {data.recent.length > 0 && (
        <section>
          <Head title="Entered last">
            <Go view="transactions">All transactions</Go>
          </Head>
          <TransactionTable rows={data.recent} />
        </section>
      )}
    </>
  );
}

function Welcome() {
  const { path, reload } = useLedger();
  const { busy, error, submit } = useSubmit();
  return (
    <section className="welcome">
      <div>
        <h2>Your books are empty</h2>
        <p>
          Look around with a made-up company first, or start with your own journal entry, invoice or bill. You can remove the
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
        Add example numbers
      </button>
      <Go view="new" params={{ kind: "journal" }} className="button button-quiet">
        Enter opening balances
      </Go>
    </section>
  );
}

function Change({ value, before, good, than }: { value: number; before: number; good: 1 | -1; than: string }) {
  if (!before) return <dd className="tile-change">Nothing in {than}</dd>;
  const change = (value - before) / Math.abs(before);
  const tone = change === 0 ? "" : change * good > 0 ? "better" : "worse";
  return (
    <dd className="tile-change">
      <span className={tone}>
        {change > 0 ? "+" : ""}
        {share(change)}
      </span>{" "}
      from {than}
    </dd>
  );
}

function Balance({ name, value, view, params }: { name: string; value: number; view: string; params: Record<string, string> }) {
  return (
    <div className="tile">
      <dt>{name}</dt>
      <dd>
        <Go view={view} params={params}>
          {dollars(value)}
        </Go>
      </dd>
      <dd className="tile-change">Today</dd>
    </div>
  );
}

function Reminders({ items }: { items: Home["reminders"] }) {
  if (items.length === 0) return <p className="hint">Nothing needs attention.</p>;
  return (
    <ul className="portlet-list reminders">
      {items.map(({ key, count, total, month }) => {
        const many = count === 1 ? "" : "s";
        if (key === "close") {
          return (
            <li key={key}>
              <CalendarCheck size={18} aria-hidden />
              <Go view="setup">Check and close {month}</Go>
            </li>
          );
        }
        const late = key !== "bills";
        const kind = key === "late_invoices" ? "invoice" : "bill";
        const text = late ? `${count} ${kind}${many} overdue` : `${count} bill${many} due within a week`;
        return (
          <li key={key} className={late ? "late" : undefined}>
            {late ? <AlertCircle size={18} aria-hidden /> : <Clock size={18} aria-hidden />}
            <Go view="transactions" params={{ kind, status: late ? "overdue" : "unpaid" }}>
              {text}
            </Go>
            <span>{amount(total)}</span>
          </li>
        );
      })}
    </ul>
  );
}
