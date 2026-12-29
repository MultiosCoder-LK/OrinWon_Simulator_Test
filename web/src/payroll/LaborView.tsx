import { useState } from "react";
import { post } from "../api";
import { Dialog } from "../budget/Dialog";
import { Head } from "../ledger/Parts";
import { usePay } from "./context";
import { Ask, Check, Field } from "./Parts";
import type { Labor } from "./types";

/** What time can be charged to. */
export function LaborView() {
  const { path, basics, reload } = usePay();
  const [editing, setEditing] = useState<Labor | "new">();
  return (
    <>
      <Head
        title="Labor accounts"
        detail="What hours are charged to, such as a team, a place or a project. Each gets its own wage accounts in the ledger."
      >
        <button data-writes type="button" className="button" onClick={() => setEditing("new")}>
          New labor account
        </button>
      </Head>
      {basics.labor.length === 0 ? (
        <p className="empty">No labor accounts yet.</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Code</th>
                <th scope="col">Name</th>
                <th scope="col">Wages are</th>
                <th scope="col">Regular wages go to</th>
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {basics.labor.map((labor) => (
                <tr key={labor.id} className={labor.active ? undefined : "is-inactive"}>
                  <td>{labor.code}</td>
                  <td>
                    {labor.name}
                    {!labor.active && " (inactive)"}
                  </td>
                  <td>{labor.direct ? "Cost of sales" : "Operating expenses"}</td>
                  <td>{`${labor.direct ? 50 : 60}1${labor.code}`}</td>
                  <td>
                    <div className="item-actions">
                      <button data-writes type="button" className="text-button" onClick={() => setEditing(labor)}>
                        Edit
                      </button>
                      <Ask
                        label="Delete"
                        title={`Delete ${labor.name}?`}
                        action="Delete"
                        className="text-button"
                        onYes={() => post(`${path}/labor/${labor.id}/delete`).then(reload)}
                      >
                        One that has been used can't be deleted. Make it inactive instead.
                      </Ask>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && <LaborDialog labor={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

function LaborDialog({ labor, onClose }: { labor?: Labor; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const next = Math.min(Math.max(0, ...basics.labor.map((other) => Number(other.code))) + 100, 999);
  const [typed, setTyped] = useState({
    code: labor?.code ?? String(next).padStart(3, "0"),
    name: labor?.name ?? "",
    direct: labor?.direct ?? false,
    active: labor?.active ?? true,
  });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  return (
    <Dialog
      title={labor ? "Edit labor account" : "New labor account"}
      action="Save"
      onSubmit={() => post(`${path}/labor${labor ? `/${labor.id}` : ""}`, typed).then(reload)}
      onClose={onClose}
    >
      <Field label="Name" required autoFocus maxLength={30} value={typed.name} onChange={(name) => change({ name })} />
      <Field
        label="Code"
        required
        inputMode="numeric"
        maxLength={3}
        hint="Three digits, which end the numbers of its ledger accounts."
        value={typed.code}
        onChange={(code) => change({ code })}
      />
      <Check
        label="Its wages are a cost of sales, such as making or delivering what you sell"
        checked={typed.direct}
        onChange={(direct) => change({ direct })}
      />
      {labor && <Check label="Can be chosen for new time" checked={typed.active} onChange={(active) => change({ active })} />}
    </Dialog>
  );
}
