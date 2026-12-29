import { useState } from "react";
import { post } from "../api";
import { Dialog } from "../budget/Dialog";
import { dollars, plain } from "../ledger/amounts";
import { Field, Pick } from "../payroll/Parts";
import { useTravel } from "./context";
import { FilesField, useFiles } from "./Files";
import type { Cost } from "./types";

/** Adds something that a trip will cost, or changes it, with its quotes. */
export function CostDialog({ trip, cost, onClose }: { trip: number; cost?: Cost; onClose: () => void }) {
  const { path, basics, reload } = useTravel();
  const [typed, setTyped] = useState({
    category: String(cost?.category_id ?? ""),
    vendor: cost?.vendor ?? "",
    note: cost?.note ?? "",
    amount: plain(cost?.amount ?? null),
  });
  // What was saved stays saved when a quote after it fails, so that trying again doesn't add it twice.
  const [saved, setSaved] = useState(cost?.id);
  const files = useFiles(cost?.quotes);
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));

  async function save() {
    const address = saved ? `${path}/costs/${saved}` : `${path}/forms/${trip}/costs`;
    const { id } = await post<{ id: number }>(address, { ...typed, category: Number(typed.category) });
    setSaved(id);
    await files.send(`costs/${id}`);
    reload();
  }

  return (
    <Dialog title={cost ? "Change the cost" : "Add a cost"} action="Save" onSubmit={save} onClose={onClose}>
      <Pick label="Kind" value={typed.category} onChange={(category) => change({ category })}>
        <option value="">Choose a kind</option>
        {basics.categories
          .filter((one) => one.active || String(one.id) === typed.category)
          .map((one) => (
            <option key={one.id} value={one.id}>
              {one.name}
            </option>
          ))}
      </Pick>
      <Field label="Amount in dollars" inputMode="decimal" required value={typed.amount} onChange={(amount) => change({ amount })} />
      <Field
        label="Company and details (optional)"
        placeholder="Airline or hotel, times, number of nights"
        value={typed.vendor}
        onChange={(vendor) => change({ vendor })}
      />
      <Field label="Note (optional)" placeholder="Without a quote, say why there is none" value={typed.note} onChange={(note) => change({ note })} />
      <FilesField
        label="Quotes"
        hint={`A screenshot or PDF of up to 10 MB. Needed from ${dollars(basics.settings.quote_from)}.`}
        files={files}
      />
    </Dialog>
  );
}
