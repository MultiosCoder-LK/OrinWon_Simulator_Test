import { explain } from "../api";
import { Select } from "../budget/Controls";
import { amount } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { DayInput, Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { usePay } from "./context";
import { Downloads } from "./Parts";
import { REPORTS, type Report, type ReportName } from "./types";

/** The quarters of this year and last year, newest first, after the two years themselves. */
function periods(today: string): [string, string, string][] {
  const year = Number(today.slice(0, 4));
  const ends = ["03-31", "06-30", "09-30", "12-31"];
  const found: [string, string, string][] = [year, year - 1].map((one) => [`${one}`, `${one}-01-01`, `${one}-12-31`]);
  for (const one of [year, year - 1]) {
    for (let quarter = 4; quarter > 0; quarter--) {
      const start = `${one}-${String(quarter * 3 - 2).padStart(2, "0")}-01`;
      if (start <= today) found.push([`Quarter ${quarter} of ${one}`, start, `${one}-${ends[quarter - 1]}`]);
    }
  }
  return found;
}

export function ReportsView() {
  const { path, basics, revision } = usePay();
  const view = useView();
  const name = (view.get("name") in REPORTS ? view.get("name") : "register") as ReportName;
  const known = periods(basics.today);
  const first = view.get("first") || known[0]![1];
  const last = view.get("last") || known[0]![2];
  const { data, error } = useLoaded<Report>(`${path}/reports/${name}?first=${first}&last=${last}`, revision);
  const chosen = known.findIndex(([, start, end]) => start === first && end === last);
  return (
    <>
      <Head title={REPORTS[name]} detail="By pay day, from finished pay runs.">
        <Downloads from={`reports/${name}/export`} params={{ first, last }} />
      </Head>
      <div className="plan-bar">
        <Select label="Report" value={name} onChange={(next) => view.set({ name: next })}>
          {Object.entries(REPORTS).map(([key, title]) => (
            <option key={key} value={key}>
              {title}
            </option>
          ))}
        </Select>
        <Select
          label="Period"
          value={chosen}
          onChange={(next) => {
            const period = known[Number(next)];
            if (period) view.set({ first: period[1], last: period[2] });
          }}
        >
          {known.map(([title], index) => (
            <option key={title} value={index}>
              {title}
            </option>
          ))}
          {chosen < 0 && <option value={-1}>Other dates</option>}
        </Select>
        <DayInput label="From" value={first} onChange={(day) => day && view.set({ first: day, last })} />
        <DayInput label="To" value={last} onChange={(day) => day && view.set({ first, last: day })} />
      </div>
      {error && <p>{explain(error)}</p>}
      {data && data.rows.length === 0 && <p className="empty">Nothing was paid in this period.</p>}
      {data && data.rows.length > 0 && (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                {data.columns.map((column, place) => (
                  <th key={column} scope="col" className={place < data.texts ? undefined : "number"}>
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[...data.rows, ...(data.total ? [data.total] : [])].map((row, index) => (
                <tr key={index} className={index === data.rows.length ? "total" : undefined}>
                  {row.map((cell, place) => (
                    <td key={place} className={place < data.texts ? undefined : "number"}>
                      {typeof cell === "number" ? amount(cell) : /^\d{4}-\d\d-\d\d$/.test(cell ?? "") ? showDay(cell) : cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
