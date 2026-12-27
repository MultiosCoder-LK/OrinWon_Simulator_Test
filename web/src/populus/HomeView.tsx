import { AlertCircle, CalendarCheck } from "lucide-react";
import { useState } from "react";
import { explain } from "../api";
import { dollars } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { Go, usePay } from "../payroll/context";
import { useLoaded } from "../useLoaded";
import type { Overview } from "./types";

const FIRST = 8;

/** How many people there are, what is missing on their records, and what is about to happen. */
export function HomeView() {
  const { path, revision } = usePay();
  const { data, error } = useLoaded<Overview>(`${path}/overview`, revision);
  const [showsAll, setShowsAll] = useState(false);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const tiles: [string, string | number, string][] = [
    ["People", data.people, `${data.full} full time, ${data.people - data.full} part time`],
    ["Usual pay for a year", dollars(data.yearly_pay), "Everyone's hours or salary now"],
    ["Hired in 12 months", data.hired, `${data.left} left`],
    ["In a union", data.union, `${data.sca} on an SCA contract`],
  ];
  const attention = showsAll ? data.attention : data.attention.slice(0, FIRST);
  return (
    <>
      <Head title="Overview">
        <Go view="hire" className="button">
          Hire someone
        </Go>
      </Head>
      <dl className="tiles">
        {tiles.map(([name, value, detail]) => (
          <div key={name} className="tile">
            <dt>{name}</dt>
            <dd>{value}</dd>
            <dd className="tile-change">{detail}</dd>
          </div>
        ))}
      </dl>
      <div className="sides">
        <section className="plan-card">
          <h3>Needs attention</h3>
          {data.attention.length === 0 && <p className="hint">Nothing. Every record is complete.</p>}
          <ul className="populus-list">
            {attention.map((row) => (
              <li key={row.id}>
                <AlertCircle size={18} aria-hidden />
                <div>
                  <Go view="person" params={{ id: row.id }}>
                    {row.name}
                  </Go>
                  {row.flags.map((flag) => (
                    <span key={flag} className="hint">
                      {flag}
                    </span>
                  ))}
                </div>
              </li>
            ))}
          </ul>
          {data.attention.length > FIRST && !showsAll && (
            <button type="button" className="text-button" onClick={() => setShowsAll(true)}>
              Show all {data.attention.length}
            </button>
          )}
        </section>
        <section className="plan-card">
          <h3>In the next 60 days</h3>
          {data.coming.length === 0 && <p className="hint">Nobody starts, leaves or earns more leave.</p>}
          <ul className="populus-list">
            {data.coming.map((row, index) => (
              <li key={index}>
                <CalendarCheck size={18} aria-hidden />
                <div>
                  <Go view="person" params={{ id: row.id }}>
                    {row.name}
                  </Go>
                  <span className="hint">
                    {showDay(row.day)}: {row.text}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}
