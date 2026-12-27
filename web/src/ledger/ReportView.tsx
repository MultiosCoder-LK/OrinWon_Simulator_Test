import { Printer } from "lucide-react";
import { Select } from "../budget/Controls";
import { explain } from "../api";
import { useLoaded } from "../useLoaded";
import { amount, share } from "./amounts";
import { Go, useLedger, useView } from "./context";
import { fiscalStart, period } from "./days";
import { DayInput, Export, Head, PeriodPicker } from "./Parts";
import { REPORTS, type Report, type ReportColumn, type ReportName, type ReportRow } from "./types";

const COMPARE = { none: "Nothing", previous: "Period before", year: "Year before" };
const COMPARE_DAY = { none: "Nothing", previous: "End of last month", year: "Year before" };

/** A statement with its choices. Its numbers open the transactions behind them. */
export function ReportView() {
  const { path, basics, revision } = useLedger();
  const view = useView();
  const wanted = view.get("name") as ReportName;
  const name = wanted in REPORTS ? wanted : "income";
  const usual = period("to-date", basics.today, basics.settings.fiscal_month);
  const isPeriod = name === "income" || name === "cash";
  const params: Record<string, string> = { last: view.get("last") || basics.today };
  if (isPeriod) {
    params.first = view.get("first") || usual.first;
    params.by = view.get("by") || "total";
  }
  if (isPeriod || name === "balance") params.compare = view.get("compare") || "none";
  const { data, error } = useLoaded<Report>(`${path}/reports/${name}?${new URLSearchParams(params)}`, revision);

  return (
    <>
      <Head title={REPORTS[name]} detail={data && `${basics.settings.company} · ${data.period}`}>
        <button type="button" className="button button-quiet with-icon" onClick={() => window.print()}>
          <Printer size={18} aria-hidden />
          Print
        </button>
        <Export from={`reports/${name}/export`} params={params} />
      </Head>
      <div className="plan-bar">
        {isPeriod ? (
          <>
            <PeriodPicker value={{ first: params.first!, last: params.last! }} onChange={view.set} />
            <Select label="Columns" value={params.by!} onChange={(by) => view.set({ by })}>
              <option value="total">Total only</option>
              <option value="month">Months</option>
              <option value="quarter">Quarters</option>
            </Select>
          </>
        ) : (
          <DayInput label="As of" value={params.last!} onChange={(last) => last && view.set({ last })} />
        )}
        {params.compare && (params.by ?? "total") === "total" && (
          <Select label="Compare with" value={params.compare} onChange={(compare) => view.set({ compare })}>
            {Object.entries(isPeriod ? COMPARE : COMPARE_DAY).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </div>
      {error && <p>{explain(error)}</p>}
      {data?.warning && (
        <p className="error" role="alert">
          {data.warning}
        </p>
      )}
      {data && <ReportTable data={data} />}
    </>
  );
}

function ReportTable({ data }: { data: Report }) {
  return (
    <div className="table-frame statement" tabIndex={0} role="region" aria-label={data.title}>
      <table>
        <thead>
          <tr>
            <th scope="col">
              <span className="visually-hidden">Name</span>
            </th>
            {data.columns.map((column, index) => (
              <th key={index} scope="col" className="number">
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row, index) => (
            <tr key={index} className={`row-${row.kind}`}>
              <th scope="row" style={{ paddingLeft: 18 + row.depth * 20 }}>
                {row.party ? (
                  <Go view="party" params={{ id: row.party }}>
                    {row.name}
                  </Go>
                ) : (
                  row.name
                )}
              </th>
              {data.columns.map((column, place) => (
                <td key={place} className="number">
                  <Value row={row} column={column} value={row.values[place] ?? null} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Value({ row, column, value }: { row: ReportRow; column: ReportColumn; value: number | null }) {
  const { settings } = useLedger().basics;
  if (column.kind === "percent") return row.values.length > 0 ? share(value) : "";
  if (value === null) return "";
  const text = value === 0 ? "–" : amount(value);
  const { last } = column;
  if (!last || value === 0) return text;
  if (row.account) {
    return (
      <Go view="register" params={{ account: row.account, first: row.first ?? column.first, last }}>
        {text}
      </Go>
    );
  }
  if (row.cash) {
    return (
      <Go view="cash" params={{ line: row.cash, first: column.first, last }}>
        {text}
      </Go>
    );
  }
  if (row.link === "income") {
    return (
      <Go view="report" params={{ name: "income", first: fiscalStart(last, settings.fiscal_month), last }}>
        {text}
      </Go>
    );
  }
  return text;
}
