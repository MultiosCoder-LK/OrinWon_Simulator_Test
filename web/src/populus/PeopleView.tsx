import { useState } from "react";
import { explain } from "../api";
import { Select } from "../budget/Controls";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { Go, usePay } from "../payroll/context";
import { payOf } from "../payroll/EmployeesView";
import { Check, Downloads } from "../payroll/Parts";
import { useLoaded } from "../useLoaded";
import { useChoices } from "./PopulusPage";
import type { PersonRow } from "./types";

export function PeopleView() {
  const { path, basics, revision } = usePay();
  const choices = useChoices();
  const { data, error } = useLoaded<PersonRow[]>(`${path}/people`, revision);
  const [text, setText] = useState("");
  const [place, setPlace] = useState("");
  const [group, setGroup] = useState("");
  const [showsAll, setShowsAll] = useState(false);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;

  const left = (row: PersonRow) => row.ended !== null && row.ended < basics.today;
  const places = [...new Set(data.map((row) => row.location).filter(Boolean))].sort();
  const wanted = text.trim().toLowerCase();
  const inGroup = (row: PersonRow) =>
    !group || row.schedule === group || row.worker_type === group || (group === "union" && row.union) || (group === "sca" && row.sca);
  const shown = data.filter(
    (row) =>
      (showsAll || !left(row)) &&
      (!place || row.location === place) &&
      inGroup(row) &&
      [row.number, row.name, row.preferred_name, row.job_title, row.email, row.manager, row.grade].join(" ").toLowerCase().includes(wanted),
  );
  return (
    <>
      <Head title="People" detail={`${shown.length} of ${data.filter((row) => showsAll || !left(row)).length}`}>
        <Downloads from="people/file" params={{}} />
        <Go view="hire" className="button">
          Hire someone
        </Go>
      </Head>
      <div className="plan-bar">
        <label className="pick grow">
          <span className="pick-label">Search by name, title, manager or number</span>
          <input type="search" className="input" value={text} onChange={(event) => setText(event.target.value)} />
        </label>
        {places.length > 0 && (
          <Select label="Work location" value={place} onChange={setPlace}>
            <option value="">All</option>
            {places.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </Select>
        )}
        <Select label="Show" value={group} onChange={setGroup}>
          <option value="">Everyone</option>
          {Object.entries({ ...choices.schedules, ...choices.worker_types, union: "In a union", sca: "On an SCA contract" }).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Select>
        {data.some(left) && <Check label="Show people who left" checked={showsAll} onChange={setShowsAll} />}
      </div>
      {shown.length === 0 ? (
        <p className="empty">{data.length === 0 ? "Nobody is here yet. Hire the first person." : "Nobody matches."}</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Location</th>
                <th scope="col">Manager</th>
                <th scope="col">Schedule</th>
                <th scope="col">Hired</th>
                <th scope="col">Grade</th>
                <th className="number">Pay</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((row) => (
                <tr key={row.id} className={left(row) ? "is-inactive" : undefined}>
                  <td>
                    <Go view="person" params={{ id: row.id }}>
                      {row.name}
                    </Go>
                    {row.clocked_in && <span className="pill pill-paid">Clocked in</span>}
                    {row.flags.length > 0 && !left(row) && (
                      <span className="pill pill-partial" title={row.flags.join("\n")}>
                        {row.flags.length} to check
                      </span>
                    )}
                    <div className="hint">{row.job_title || "No job title"}</div>
                  </td>
                  <td>{row.location || row.state}</td>
                  <td>{row.manager}</td>
                  <td>
                    {choices.schedules[row.schedule]}
                    {row.worker_type !== "regular" && <div className="hint">{choices.worker_types[row.worker_type]}</div>}
                  </td>
                  <td>
                    {showDay(row.hired)}
                    <div className="hint">
                      {row.months} month{row.months === 1 ? "" : "s"}
                    </div>
                  </td>
                  <td>{row.grade}</td>
                  <td className="number">{payOf(row.pay_kind, row.pay_rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
