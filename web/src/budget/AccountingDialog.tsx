import { useEffect, useState, type ReactNode } from "react";
import { explain, post } from "../api";
import { useLoaded } from "../useLoaded";
import type { PanelProps } from "./BudgetPage";
import { Select } from "./Controls";
import { Dialog } from "./Dialog";
import { cell, count } from "./format";
import { MONTHS, STATEMENTS, type Account, type LedgerAccount, type LedgerData, type LedgerReport, type Statement } from "./types";

type Choices = Record<string, string>;

/** Brings the actuals in from Accounting, after showing where each account goes and what will change. */
export function AccountingDialog({ path, model, year: shownYear, send, settings, onClose, children }: PanelProps & { onClose: () => void; children: ReactNode }) {
  const [year, setYear] = useState(shownYear);
  const [first, setFirst] = useState(1);
  const [last, setLast] = useState(() => lastFinished(shownYear));
  // What was chosen here. The other accounts keep what the server says.
  const [chosen, setChosen] = useState<Choices>({});
  const [close, setClose] = useState(false);
  const [form, setForm] = useState<object>();
  const [checked, setChecked] = useState<{ form: object; report?: LedgerReport; problem?: string }>();
  const { data, error } = useLoaded<LedgerData>(`${path}/accounting?${new URLSearchParams({ year: `${year}`, first: `${first}`, last: `${last}` })}`);

  const closed = model.years.find((known) => known.year === year)?.closed_months ?? 0;
  const canClose = model.can_set_up && last > closed && last <= lastFinished(year, 0);
  const closes = canClose && close;

  useEffect(() => {
    const next = { year, first, last, choices: chosen, close: closes };
    setForm(next);
    const controller = new AbortController();
    post<LedgerReport>(`${path}/accounting`, { ...next, check: true }, controller.signal).then(
      (report) => setChecked({ form: next, report }),
      (problem: unknown) => !controller.signal.aborted && setChecked({ form: next, problem: explain(problem) }),
    );
    return () => controller.abort();
  }, [path, year, first, last, chosen, closes]);

  const report = checked?.report;
  const isReady = Boolean(report) && checked?.form === form;
  return (
    <Dialog
      title="Import actuals from Accounting"
      action="Import"
      wide
      ready={isReady && Boolean(report!.cells || report!.added.length || closes || Object.keys(chosen).length)}
      onSubmit={async () => {
        const { version } = await send<LedgerReport>("accounting", { ...form, check: false });
        settings.set({ version, year });
      }}
      onClose={onClose}
    >
      {children}
      <p>The actuals of these months are replaced with what Accounting has. Budgets and scenarios stay as they are.</p>
      <div className="pair pair-three">
        <Select
          label="Year"
          value={year}
          onChange={(value) => {
            setYear(Number(value));
            setLast(Math.max(first, lastFinished(Number(value))));
          }}
        >
          {model.years.map((known) => (
            <option key={known.year}>{known.year}</option>
          ))}
        </Select>
        <Select
          label="From"
          value={first}
          onChange={(value) => {
            setFirst(Number(value));
            setLast(Math.max(last, Number(value)));
          }}
        >
          <MonthOptions />
        </Select>
        <Select
          label="To"
          value={last}
          onChange={(value) => {
            setLast(Number(value));
            setFirst(Math.min(first, Number(value)));
          }}
        >
          <MonthOptions />
        </Select>
      </div>
      {last > lastFinished(year, 0) && <p className="hint">{MONTHS[last - 1]} {year} isn't over, so more may be added to it in Accounting.</p>}
      {canClose && (
        <label className="check">
          <input type="checkbox" checked={close} onChange={(event) => setClose(event.target.checked)} />
          Close the months to {MONTHS[last - 1]}, so the forecast uses these actuals
        </label>
      )}
      <div className="import-result" aria-live="polite">
        {!checked && <p>Reading Accounting…</p>}
        {checked?.problem && <p className="worse">{checked.problem}</p>}
        {report && <Report report={report} />}
      </div>
      {error && <p className="error">{explain(error)}</p>}
      {data && (
        <Accounts data={data} accounts={model.accounts} canChoose={model.can_set_up} chosen={chosen} onChoose={(id, choice) => setChosen((before) => ({ ...before, [id]: choice }))} />
      )}
    </Dialog>
  );
}

/** The newest month of a year that is over, or `none` when there isn't one. */
function lastFinished(year: number, none = 1): number {
  const today = new Date();
  if (year !== today.getFullYear()) return year < today.getFullYear() ? 12 : none;
  return today.getMonth() || none;
}

function MonthOptions() {
  return MONTHS.map((name, index) => (
    <option key={name} value={index + 1}>
      {name}
    </option>
  ));
}

function Report({ report }: { report: LedgerReport }) {
  const isOff = report.checks.some((check) => Math.abs(check.books - check.plan) >= 0.005);
  return (
    <>
      <p>
        <strong>
          {report.cells
            ? `Changes ${count(report.cells, "amount", "amounts")}.`
            : "The actuals already match Accounting."}
        </strong>{" "}
        Accounting fills {count(report.lines, "line", "lines")} of this plan.
      </p>
      {(report.added.length > 0 || report.skipped.length > 0) && (
        <ul>
          {report.added.length > 0 && <li>New lines: {report.added.join(", ")}. Undo doesn't remove these.</li>}
          {report.skipped.length > 0 && <li>Left out: {report.skipped.join(", ")}.</li>}
        </ul>
      )}
      {report.checks.length > 0 && (
        <table>
          <thead>
            <tr>
              <th scope="col">After importing</th>
              <th scope="col">Accounting</th>
              <th scope="col">Plan</th>
            </tr>
          </thead>
          <tbody>
            {report.checks.map((check) => (
              <tr key={check.name}>
                <td>{check.name === check.line ? check.name : `${check.name} (${check.line} in the plan)`}</td>
                <td>{cell(check.books, "money")}</td>
                <td>{cell(check.plan, "money")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {isOff && (
        <p className="hint">
          These differ when an account is left out, goes to the other statement, or when a line has amounts that were typed by hand.
        </p>
      )}
    </>
  );
}

interface AccountsProps {
  data: LedgerData;
  accounts: Account[];
  canChoose: boolean;
  chosen: Choices;
  onChoose: (id: number, choice: string) => void;
}

/** Where each ledger account goes. The ones without a line in the plan come first. */
function Accounts({ data, accounts, canChoose, chosen, onChoose }: AccountsProps) {
  if (!data.accounts.length) return null;
  const isOpen = (account: LedgerAccount) => !account.is_saved && !account.choice.startsWith("use:");
  const open = data.accounts.filter(isOpen);
  const placed = data.accounts.filter((account) => !isOpen(account));
  const list = (items: LedgerAccount[]) => (
    <ul className="item-list new-lines">
      {items.map((account) => {
        const choice = chosen[account.id] ?? account.choice;
        return (
          <li key={account.id}>
            <span>
              {account.label}
              <span className="hint">
                {account.place}, {cell(account.amount, "money")}
              </span>
            </span>
            {canChoose ? (
              <select
                className="input"
                aria-label={`Where ${account.label} goes`}
                value={choice}
                onChange={(event) => onChoose(account.id, event.target.value)}
              >
                <LineOptions data={data} accounts={accounts} />
              </select>
            ) : (
              <span>{nameOf(choice, accounts)}</span>
            )}
          </li>
        );
      })}
    </ul>
  );
  return (
    <>
      {open.length > 0 && (
        <section>
          <h3>Accounts without a line in this plan</h3>
          {!canChoose && <p className="hint">Only admins can choose where these go. Until then they're left out.</p>}
          {list(open)}
        </section>
      )}
      {placed.length > 0 && (
        <details>
          <summary>Where {open.length ? "the other " : ""}{count(placed.length, "account goes", "accounts go")}</summary>
          {canChoose && <p className="hint">Importing saves these choices for next time.</p>}
          {list(placed)}
        </details>
      )}
    </>
  );
}

function nameOf(choice: string, accounts: Account[]): string {
  if (!choice.startsWith("use:")) return "Left out";
  const ids = choice.slice(4).split("/").map(Number);
  return ids.map((id) => accounts.find((account) => account.id === id)?.name).join(" or ");
}

function LineOptions({ data, accounts }: Pick<AccountsProps, "data" | "accounts">) {
  return (
    <>
      <option value="skip">Leave it out</option>
      {(Object.keys(STATEMENTS) as Statement[]).map((statement) => (
        <optgroup key={statement} label={STATEMENTS[statement]}>
          {accounts
            .filter((account) => account.statement === statement && data.lines.includes(account.id))
            .map((account) => {
              const out = data.pairs.find(([into]) => into === account.id)?.[1];
              return [
                out && (
                  <option key={`${account.id}/${out}`} value={`use:${account.id}/${out}`}>
                    {nameOf(`use:${account.id}/${out}`, accounts)}
                  </option>
                ),
                <option key={account.id} value={`use:${account.id}`}>
                  {account.name}
                </option>,
              ];
            })}
        </optgroup>
      ))}
      <optgroup label="Add a line">
        {accounts
          .filter((account) => data.totals.includes(account.id))
          .map((account) => (
            <option key={account.id} value={`add:${account.id}`}>
              New, part of {account.name}
            </option>
          ))}
      </optgroup>
    </>
  );
}
