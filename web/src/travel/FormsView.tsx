import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { Switch } from "../budget/Controls";
import { useView } from "../ledger/context";
import { Head } from "../ledger/Parts";
import { Field, Lines, Pick } from "../payroll/Parts";
import { useRights } from "../rights";
import { useLoaded } from "../useLoaded";
import { FormTable, placeOf, useTravel } from "./context";
import type { FormKind, FormRow } from "./types";

const WORDS = {
  report: { title: "Expenses", add: "New report", none: "No expense reports yet. Start one, then add what you spent." },
  trip: { title: "Trips", add: "Plan a trip", none: "No trips yet. Plan one, and add what it will cost with the quotes." },
};

export function FormsView({ kind }: { kind: FormKind }) {
  const { path, basics, revision } = useTravel();
  const { may } = useRights();
  const seesAll = may("read", placeOf(kind === "report" ? "expenses" : "trips"), placeOf("payable"));
  const [whose, setWhose] = useState<"mine" | "all">(basics.me ? "mine" : "all");
  const [adding, setAdding] = useState(false);
  const everyone = seesAll && whose === "all";
  const { data, error } = useLoaded<FormRow[]>(`${path}/forms?kind=${kind}&everyone=${everyone}`, revision);
  const words = WORDS[kind];
  return (
    <>
      <Head title={words.title}>
        {(basics.me || basics.employees.length > 0) && (
          <button type="button" className="button" onClick={() => setAdding(true)}>
            {words.add}
          </button>
        )}
      </Head>
      {seesAll && (
        <div className="plan-bar">
          <Switch label="Show" value={whose} options={{ mine: "Mine", all: "Everyone's" }} onChange={setWhose} />
        </div>
      )}
      {error && <p>{explain(error)}</p>}
      {data && (data.length > 0 ? <FormTable rows={data} withEmployee={everyone} /> : <p className="empty">{words.none}</p>)}
      {adding && <FormDialog kind={kind} onClose={() => setAdding(false)} />}
    </>
  );
}

export interface FormStart {
  id?: number;
  title: string;
  purpose: string;
  starts: string;
  ends: string;
  trip?: number;
}

/** Starts a trip or a report, or changes what it is about. */
export function FormDialog({
  kind,
  start = { title: "", purpose: "", starts: "", ends: "" },
  onSaved,
  onClose,
}: {
  kind: FormKind;
  start?: FormStart;
  /** What happens instead of opening it. */
  onSaved?: (id: number) => unknown;
  onClose: () => void;
}) {
  const { path, basics, reload } = useTravel();
  const view = useView();
  const [typed, setTyped] = useState(start);
  const [employee, setEmployee] = useState(String(basics.me ?? ""));
  const change = (changes: Partial<FormStart>) => setTyped((before) => ({ ...before, ...changes }));
  const isNew = !start.id;

  async function save() {
    const body = { ...typed, starts: typed.starts || null, ends: typed.ends || null, employee: Number(employee) || null };
    const { id } = await post<{ id: number }>(`${path}/forms/${isNew ? `new/${kind}` : start.id}`, body);
    reload();
    if (onSaved) await onSaved(id);
    else if (isNew) view.go("form", { id });
  }

  return (
    <Dialog
      title={isNew ? (kind === "report" ? "New expense report" : "Plan a trip") : "Change the details"}
      action={isNew ? (kind === "report" ? "Start report" : "Start trip") : "Save"}
      onSubmit={save}
      onClose={onClose}
    >
      {isNew && !start.trip && basics.employees.length > 0 && (
        <Pick label="For" value={employee} onChange={setEmployee}>
          <option value="">Choose an employee</option>
          {basics.employees.map((person) => (
            <option key={person.id} value={person.id}>
              {person.name}
              {person.id === basics.me && " (you)"}
            </option>
          ))}
        </Pick>
      )}
      <Field
        label="Name"
        required
        autoFocus
        maxLength={120}
        placeholder="Client visit in Denver"
        value={typed.title}
        onChange={(title) => change({ title })}
      />
      <Lines label="Business purpose" value={typed.purpose} onChange={(purpose) => change({ purpose })} />
      <div className="fields travel-pair">
        <Field label="First day" type="date" value={typed.starts} onChange={(starts) => change({ starts })} />
        <Field label="Last day" type="date" min={typed.starts} value={typed.ends} onChange={(ends) => change({ ends })} />
      </div>
    </Dialog>
  );
}
