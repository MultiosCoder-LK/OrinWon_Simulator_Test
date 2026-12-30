import { Fragment, useState } from "react";
import { explain, post } from "../api";
import { useLoaded } from "../useLoaded";
import { useTitle } from "../useTitle";
import { KindIcon } from "./DataPane";
import { useReporting } from "./model";
import type { Kind } from "./types";

interface Found {
  /** Where it is in the database. */
  table: string;
  column: string;
  name: string;
  kind: Kind;
  groups: number[];
}

interface News {
  tables: { name: string; section: string; new: boolean; fields: Found[] }[];
  groups: { id: number; name: string }[];
  left_out: { table: string; column: string; why: string }[];
}

/** For admins: the fields that came from new tables and columns of the database, and who sees them. */
export function NewFieldsView() {
  const { path, revision, reload } = useReporting();
  const { data, error } = useLoaded<News>(`${path}/new`, revision);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  useTitle("New fields");
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;

  async function turn(fields: Found[], group: number, on: boolean) {
    setBusy(true);
    setProblem("");
    try {
      await post(`${path}/new`, { fields: fields.map((one) => [one.table, one.column]), group, on });
    } catch (failure) {
      setProblem(explain(failure));
    }
    setBusy(false);
    reload();
  }

  const sees = (fields: Found[], group: number) => fields.filter((one) => one.groups.includes(group)).length;
  return (
    <>
      <p className="hint">New tables and columns in the database show up here and under Data by themselves. Only admins see them until you check a user group. A group you check sees the field for every row of a new table, so look at what is in it first.</p>
      <p className="error" role="alert">{problem}</p>
      {data.tables.length > 0 && !data.groups.length && <p className="hint">There are no user groups yet. Make one on the Admin page.</p>}
      {data.tables.map((table) => (
        <section key={table.name} className="field-group">
          <h2>{table.name}</h2>
          <p className="hint">{table.new ? `New table${table.section === "Other" ? "" : ` in ${table.section}`}` : `New fields in a table of ${table.section}. A group also needs access to that table's own tab`}</p>
          <div className="opening-scroll">
            <table className="openings">
              <thead>
                <tr><th scope="col">Field</th>{data.groups.map((group) => <th key={group.id} scope="col">{group.name}</th>)}</tr>
              </thead>
              <tbody>
                {table.fields.length > 1 && (
                  <tr className="opening-all">
                    <th scope="row">All of them</th>
                    {data.groups.map((group) => {
                      const count = sees(table.fields, group.id);
                      return (
                        <td key={group.id}>
                          <label><input type="checkbox" disabled={busy} checked={count === table.fields.length} aria-label={`${group.name} sees all of ${table.name}`}
                            ref={(box) => { if (box) box.indeterminate = count > 0 && count < table.fields.length; }}
                            onChange={(event) => turn(table.fields, group.id, event.target.checked)} /></label>
                        </td>
                      );
                    })}
                  </tr>
                )}
                {table.fields.map((one) => (
                  <tr key={`${one.table}.${one.column}`}>
                    <th scope="row"><span><KindIcon kind={one.kind} />{one.name}</span></th>
                    {data.groups.map((group) => (
                      <td key={group.id}>
                        <label><input type="checkbox" disabled={busy} checked={one.groups.includes(group.id)} aria-label={`${group.name} sees ${one.name}`}
                          onChange={(event) => turn([one], group.id, event.target.checked)} /></label>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
      {!data.tables.length && <p className="empty">There is nothing new in the database yet.</p>}
      {data.left_out.length > 0 && (
        <section className="field-group">
          <h2>Left out</h2>
          <p className="hint">These are new too, but they aren't fields for anyone.</p>
          <dl className="left-out">
            {data.left_out.map((one) => (
              <Fragment key={`${one.table}.${one.column}`}><dt>{one.table}.{one.column}</dt><dd>{one.why}</dd></Fragment>
            ))}
          </dl>
        </section>
      )}
    </>
  );
}
