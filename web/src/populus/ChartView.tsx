import { explain } from "../api";
import { Head } from "../ledger/Parts";
import { Go, usePay } from "../payroll/context";
import { useLoaded } from "../useLoaded";
import type { PersonRow } from "./types";

/** Who reports to whom. */
export function ChartView() {
  const { path, basics, revision } = usePay();
  const { data, error } = useLoaded<PersonRow[]>(`${path}/people`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const here = data.filter((row) => row.ended === null || row.ended >= basics.today);
  const known = new Set(here.map((row) => row.id));
  // Someone whose manager has left stands at the top until they get another one.
  const top = here.filter((row) => row.manager_id === null || !known.has(row.manager_id));
  const under = (id: number) => here.filter((row) => row.manager_id === id);
  return (
    <>
      <Head title="Organization" detail="Who reports to whom. Choose someone and change their job to move them." />
      {here.length === 0 ? <p className="empty">Nobody is here yet.</p> : <Team people={top} under={under} />}
    </>
  );
}

function Team({ people, under }: { people: PersonRow[]; under: (id: number) => PersonRow[] }) {
  return (
    <ul className="team">
      {people.map((row) => {
        const team = under(row.id);
        return (
          <li key={row.id}>
            <div className="team-person">
              <Avatar name={row.name} />
              <div>
                <Go view="person" params={{ id: row.id }}>
                  {row.name}
                </Go>
                <span className="hint">
                  {[row.job_title, row.location].filter(Boolean).join(", ")}
                  {team.length > 0 && ` · ${team.length} direct report${team.length === 1 ? "" : "s"}`}
                </span>
              </div>
            </div>
            {team.length > 0 && <Team people={team} under={under} />}
          </li>
        );
      })}
    </ul>
  );
}

export function Avatar({ name }: { name: string }) {
  const words = name.split(" ");
  return (
    <span className="avatar" aria-hidden>
      {(words[0]?.[0] ?? "") + (words.length > 1 ? words.at(-1)![0] : "")}
    </span>
  );
}
