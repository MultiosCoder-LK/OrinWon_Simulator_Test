import { useState } from "react";
import { post } from "../api";
import { Dialog } from "../budget/Dialog";
import { dollars, plain } from "../ledger/amounts";
import { Field, Pick } from "../payroll/Parts";
import { useTravel } from "./context";
import { FilesField, useFiles } from "./Files";
import type { Expense } from "./types";

/** Adds an expense or changes one, with its receipts. */
export function ExpenseDialog({
  expense,
  form,
  onClose,
}: {
  expense?: Expense;
  /** The report it goes on. Without one it waits on the home page. */
  form?: number;
  onClose: () => void;
}) {
  const { path, basics, reload } = useTravel();
  const [typed, setTyped] = useState(() => ({
    category: String(expense?.category_id ?? ""),
    day: expense?.day ?? basics.today,
    merchant: expense?.merchant ?? "",
    city: expense?.city ?? "",
    note: expense?.note ?? "",
    amount: plain(expense ? (expense.foreign_amount ?? expense.amount) : null),
    currency: expense?.currency ?? "USD",
    exchange: expense?.exchange ? String(expense.exchange) : "",
    miles: expense?.miles ? String(expense.miles) : "",
    paid_by: expense?.paid_by ?? "employee",
  }));
  const files = useFiles(expense?.receipts);
  // What was saved stays saved when a receipt after it fails, so that trying again doesn't add it twice.
  const [saved, setSaved] = useState(expense?.id);
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  const shown = basics.categories.filter((one) => one.active || String(one.id) === typed.category);
  const category = shown.find((one) => String(one.id) === typed.category);
  const isMileage = category?.kind === "mileage";
  const isForeign = !isMileage && typed.currency.trim().toUpperCase() !== "USD";
  const rate = basics.mileage.find((one) => one.starts <= typed.day)?.rate;

  async function save() {
    const body = { ...typed, category: Number(typed.category), form: form ?? expense?.form_id ?? null, paid_by: isMileage ? "employee" : typed.paid_by };
    const { id } = await post<{ id: number }>(`${path}/expenses${saved ? `/${saved}` : ""}`, body);
    setSaved(id);
    await files.send(`expenses/${id}`);
    reload();
  }

  return (
    <Dialog title={expense ? "Change the expense" : "Add an expense"} action="Save" wide onSubmit={save} onClose={onClose}>
      <div className="fields">
        <Pick label="Kind" value={typed.category} onChange={(value) => change({ category: value })}>
          <option value="">Choose a kind</option>
          {shown.map((one) => (
            <option key={one.id} value={one.id}>
              {one.name}
            </option>
          ))}
        </Pick>
        <Field label="Day" type="date" required max={basics.today} value={typed.day} onChange={(day) => change({ day })} />
        {isMileage ? (
          <Field
            label="Miles"
            inputMode="decimal"
            required
            value={typed.miles}
            onChange={(miles) => change({ miles })}
            hint={rate ? `$${rate} a mile, so ${dollars(Math.round((Number(typed.miles.replace(/,/g, "")) || 0) * rate * 100) / 100)}` : undefined}
          />
        ) : (
          <Field label="Amount" inputMode="decimal" required value={typed.amount} onChange={(amount) => change({ amount })} />
        )}
        {!isMileage && (
          <Field label="Currency" maxLength={3} value={typed.currency} onChange={(currency) => change({ currency: currency.toUpperCase() })} />
        )}
        {isForeign && (
          <Field
            label={`Dollars for one ${typed.currency || "unit"}`}
            inputMode="decimal"
            required
            value={typed.exchange}
            onChange={(exchange) => change({ exchange })}
          />
        )}
        <Field
          label={isMileage ? "From and to" : "Paid to"}
          placeholder={isMileage ? "Office to BWI and back" : "Restaurant, hotel or taxi company"}
          required={!isMileage}
          value={typed.merchant}
          onChange={(merchant) => change({ merchant })}
        />
        <Field label="City (optional)" value={typed.city} onChange={(city) => change({ city })} />
        {!isMileage && (
          <Pick label="Paid with" value={typed.paid_by} onChange={(paid) => change({ paid_by: paid as "employee" | "card" })}>
            <option value="employee">My own money, pay me back</option>
            <option value="card">Company card</option>
          </Pick>
        )}
      </div>
      <Field
        label="Note (optional)"
        placeholder={category?.name === "Meals with clients" ? "Who was there, and what it was about" : undefined}
        value={typed.note}
        onChange={(note) => change({ note })}
      />
      <FilesField
        label="Receipts"
        hint={`A photo or PDF of up to 10 MB. Needed from ${dollars(basics.settings.receipt_from)}.`}
        files={files}
      />
    </Dialog>
  );
}
