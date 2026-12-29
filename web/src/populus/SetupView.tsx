import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount, plain } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { Go, usePay } from "../payroll/context";
import { Ask, Check, Field, Lines, Pick } from "../payroll/Parts";
import { useLoaded } from "../useLoaded";
import type { AgreementRow, Grade, Location, Setup } from "./types";

type Editing = { list: "locations"; row?: Location } | { list: "grades"; row?: Grade } | { list: "agreements"; row?: AgreementRow };

/** What is chosen for people: where they work, their pay grade, and the contracts they are under. */
export function SetupView() {
  const { path, revision, reload } = usePay();
  const { data, error } = useLoaded<Setup>(`${path}/setup`, revision);
  const [editing, setEditing] = useState<Editing>();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const actions = (edit: Editing, name: string) => (
    <div className="item-actions">
      <button data-writes type="button" className="text-button" onClick={() => setEditing(edit)}>
        Edit
      </button>
      {edit.row!.people === 0 && (
        <Ask
          label="Delete"
          title={`Delete ${name}?`}
          action="Delete"
          className="text-button"
          onYes={() => post(`${path}/setup/${edit.list}/${edit.row!.id}/delete`).then(reload)}
        >
          Nobody who works here now has it.
        </Ask>
      )}
    </div>
  );
  return (
    <>
      <Head title="Work locations" detail="The state of a location decides which state taxes payroll uses.">
        <button data-writes type="button" className="button button-quiet" onClick={() => setEditing({ list: "locations" })}>
          New location
        </button>
      </Head>
      <Rows
        header={["Name", "Address", "State", "#People", ""]}
        empty="No locations yet."
        rows={data.locations.map((row) => ({
          ...row,
          cells: [row.name, row.address, row.state || "Where they live", row.people, actions({ list: "locations", row }, row.name)],
        }))}
      />
      <Head title="Pay grades" detail="What each grade pays for a year of full-time work. Pay outside of it shows on the overview.">
        <button data-writes type="button" className="button button-quiet" onClick={() => setEditing({ list: "grades" })}>
          New pay grade
        </button>
      </Head>
      <Rows
        header={["Grade", "Name", "#Lowest", "#Highest", "#People", ""]}
        empty="No pay grades yet."
        rows={data.grades.map((row) => ({
          ...row,
          cells: [row.code, row.name, amount(row.least), amount(row.most), row.people, actions({ list: "grades", row }, row.code)],
        }))}
      />
      <Head title="Union and SCA agreements" detail="SCA is the Service Contract Act, for work on federal service contracts.">
        <button data-writes type="button" className="button button-quiet" onClick={() => setEditing({ list: "agreements" })}>
          New agreement
        </button>
      </Head>
      <Rows
        header={["Name", "Kind", "Number", "Ends", "#Health and welfare", "#People", ""]}
        empty="No agreements yet."
        rows={data.agreements.map((row) => ({
          ...row,
          cells: [
            row.name,
            row.kind === "union" ? "Union" : "SCA",
            row.number,
            showDay(row.ends),
            row.welfare === null ? "" : `${amount(row.welfare)} an hour`,
            row.people,
            actions({ list: "agreements", row }, row.name),
          ],
        }))}
      />
      <p className="hint">
        Extra pay for people under an agreement is in <Go tool="time" view="types">Pay types</Go>, leave types are in{" "}
        <Go tool="time" view="leave">Timekeeping</Go>, and benefits in <Go tool="payroll" view="plans">Payroll</Go>.
      </p>
      {editing?.list === "locations" && <LocationDialog row={editing.row} onClose={() => setEditing(undefined)} />}
      {editing?.list === "grades" && <GradeDialog row={editing.row} onClose={() => setEditing(undefined)} />}
      {editing?.list === "agreements" && <AgreementDialog row={editing.row} onClose={() => setEditing(undefined)} />}
    </>
  );
}

/** A list. A header that starts with # is over numbers. */
function Rows({
  header,
  rows,
  empty,
}: {
  header: string[];
  rows: { id: number; active: boolean; cells: React.ReactNode[] }[];
  empty: string;
}) {
  if (rows.length === 0) return <p className="empty">{empty}</p>;
  const side = (place: number) => (header[place]!.startsWith("#") ? "number" : undefined);
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            {header.map((name, place) => (
              <th key={place} scope="col" className={side(place)}>
                {name.replace("#", "")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className={row.active ? undefined : "is-inactive"}>
              {row.cells.map((cell, place) => (
                <td key={place} className={side(place)}>
                  {cell}
                  {place === 0 && !row.active && " (inactive)"}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function useSave(list: string, id: number | undefined) {
  const { path, reload } = usePay();
  return (form: object) => post(`${path}/setup/${list}${id ? `/${id}` : ""}`, form).then(reload);
}

function Active({ row, checked, onChange }: { row?: object; checked: boolean; onChange: (on: boolean) => void }) {
  return row ? <Check label="Can be chosen" checked={checked} onChange={onChange} /> : null;
}

function LocationDialog({ row, onClose }: { row?: Location; onClose: () => void }) {
  const { basics } = usePay();
  const save = useSave("locations", row?.id);
  const [typed, setTyped] = useState({ name: row?.name ?? "", address: row?.address ?? "", state: row?.state ?? "", active: row?.active ?? true });
  const change = (changes: Partial<typeof typed>) => setTyped({ ...typed, ...changes });
  return (
    <Dialog title={row ? `Edit ${row.name}` : "New work location"} action="Save" onSubmit={() => save(typed)} onClose={onClose}>
      <Field label="Name" required autoFocus maxLength={60} value={typed.name} onChange={(name) => change({ name })} />
      <Lines label="Address" value={typed.address} onChange={(address) => change({ address })} />
      <Pick label="State" value={typed.state} onChange={(state) => change({ state })}>
        <option value="">Where each person lives, for work from home</option>
        {basics.states.map((state) => (
          <option key={state}>{state}</option>
        ))}
      </Pick>
      <Active row={row} checked={typed.active} onChange={(active) => change({ active })} />
    </Dialog>
  );
}

function GradeDialog({ row, onClose }: { row?: Grade; onClose: () => void }) {
  const save = useSave("grades", row?.id);
  const [typed, setTyped] = useState({
    code: row?.code ?? "",
    name: row?.name ?? "",
    least: plain(row?.least ?? 0),
    most: plain(row?.most ?? 0),
    active: row?.active ?? true,
  });
  const change = (changes: Partial<typeof typed>) => setTyped({ ...typed, ...changes });
  return (
    <Dialog title={row ? `Edit grade ${row.code}` : "New pay grade"} action="Save" onSubmit={() => save(typed)} onClose={onClose}>
      <div className="pair">
        <Field label="Code" required autoFocus maxLength={12} placeholder="G5" value={typed.code} onChange={(code) => change({ code })} />
        <Field label="Name" maxLength={60} placeholder="Senior" value={typed.name} onChange={(name) => change({ name })} />
      </div>
      <div className="pair">
        <Field label="Lowest per year" required inputMode="decimal" value={typed.least} onChange={(least) => change({ least })} />
        <Field label="Highest per year" required inputMode="decimal" value={typed.most} onChange={(most) => change({ most })} />
      </div>
      <p className="hint">Hourly pay is compared as 2,080 hours a year.</p>
      <Active row={row} checked={typed.active} onChange={(active) => change({ active })} />
    </Dialog>
  );
}

function AgreementDialog({ row, onClose }: { row?: AgreementRow; onClose: () => void }) {
  const save = useSave("agreements", row?.id);
  const [typed, setTyped] = useState({
    kind: row?.kind ?? "union",
    name: row?.name ?? "",
    number: row?.number ?? "",
    ends: row?.ends ?? "",
    welfare: plain(row?.welfare ?? 0),
    active: row?.active ?? true,
  });
  const change = (changes: Partial<typeof typed>) => setTyped({ ...typed, ...changes });
  const isUnion = typed.kind === "union";
  return (
    <Dialog
      title={row ? `Edit ${row.name}` : "New agreement"}
      action="Save"
      onSubmit={() => save({ ...typed, ends: typed.ends || null })}
      onClose={onClose}
    >
      <Pick label="Kind" value={typed.kind} onChange={(kind) => change({ kind: kind as typeof typed.kind })}>
        <option value="union">Union contract</option>
        <option value="sca">Service Contract Act (SCA)</option>
      </Pick>
      <Field
        label="Name"
        required
        maxLength={60}
        placeholder={isUnion ? "Electrical Workers Local 12" : "Base maintenance"}
        value={typed.name}
        onChange={(name) => change({ name })}
      />
      <Field
        label={isUnion ? "Local or contract number" : "Wage determination number"}
        maxLength={60}
        value={typed.number}
        onChange={(number) => change({ number })}
      />
      <Field label="Ends on" type="date" value={typed.ends} onChange={(ends) => change({ ends })} />
      {!isUnion && (
        <Field
          label="Health and welfare per hour"
          inputMode="decimal"
          hint="As in the wage determination. It is kept here for reference and isn't added to pay."
          value={typed.welfare}
          onChange={(welfare) => change({ welfare })}
        />
      )}
      <Active row={row} checked={typed.active} onChange={(active) => change({ active })} />
    </Dialog>
  );
}
