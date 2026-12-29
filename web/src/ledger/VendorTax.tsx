import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { Check, Field, Pick } from "../payroll/Parts";
import { useRights } from "../rights";
import { useLoaded } from "../useLoaded";
import { useLedger } from "./context";
import { showDay } from "./days";
import type { VendorTaxInfo } from "./types";

/** What a vendor, or an account, can be paid for, and the box that goes in. */
export const PAID_FOR: Record<string, string> = {
  services: "Services, including parts (1099-NEC)",
  rents: "Rent (1099-MISC, box 1)",
  royalties: "Royalties (1099-MISC, box 2)",
  other: "Prizes and other income (1099-MISC, box 3)",
  medical: "Medical and health care (1099-MISC, box 6)",
  crop: "Crop insurance (1099-MISC, box 9)",
  attorney: "Settlements paid to an attorney (1099-MISC, box 10)",
  fish: "Fish bought for cash, for resale (1099-MISC, box 11)",
  none: "Never on a 1099",
};

const STATES =
  "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split(
    " ",
  );

interface Place {
  street: string;
  room: string;
  city: string;
  state: string;
  zip: string;
}

export function PlaceFields({ value, onChange }: { value: Place; onChange: (changes: Partial<Place>) => void }) {
  return (
    <>
      <div className="pair">
        <Field label="Street address" value={value.street} onChange={(street) => onChange({ street })} />
        <Field label="Room or suite" value={value.room} onChange={(room) => onChange({ room })} />
      </div>
      <Field label="City or town" value={value.city} onChange={(city) => onChange({ city })} />
      <div className="pair">
        <Pick label="State" value={value.state} onChange={(state) => onChange({ state })}>
          <option value="">Choose one</option>
          {STATES.map((state) => (
            <option key={state}>{state}</option>
          ))}
        </Pick>
        <Field label="ZIP code" maxLength={10} value={value.zip} onChange={(zip) => onChange({ zip })} />
      </div>
    </>
  );
}

interface Loaded {
  tax: VendorTaxInfo;
  classes: Record<string, string>;
}

/** The W-9 details of a vendor, on their page. */
export function VendorTax({ id }: { id: number }) {
  const { path, revision } = useLedger();
  const { data, error } = useLoaded<Loaded>(`${path}/parties/${id}/tax`, revision);
  const [editing, setEditing] = useState(false);
  const { tin, button, problem } = useTin(id, data?.tax);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const { tax, classes } = data;
  const address = [[tax.street, tax.room].filter(Boolean).join(", "), [tax.city, [tax.state, tax.zip].filter(Boolean).join(" ")].filter(Boolean).join(", ")]
    .filter(Boolean)
    .join("\n");
  return (
    <section className="plan-card">
      <div className="card-head">
        <h3>Tax details for 1099s</h3>
        <div className="view-actions">
          {button}
          <button data-writes type="button" className="button button-quiet" onClick={() => setEditing(true)}>
            Edit tax details
          </button>
        </div>
      </div>
      <dl className="facts">
        <div>
          <dt>Paid for</dt>
          <dd>{PAID_FOR[tax.box] ?? "Not decided"}</dd>
        </div>
        <div>
          <dt>Name on tax forms</dt>
          <dd>{tax.name}</dd>
        </div>
        <div>
          <dt>Kind</dt>
          <dd>
            {classes[tax.class] ?? "Unknown until you have a W-9"}
            {tax.attorney && ", law firm"}
          </dd>
        </div>
        <div>
          <dt>{tax.tin_kind === "ssn" ? "Social Security number" : "EIN"}</dt>
          <dd>{tin || "Missing"}</dd>
        </div>
        <div>
          <dt>Address on tax forms</dt>
          <dd className="lines">{address || "Missing"}</dd>
        </div>
        {tax.w9_day && (
          <div>
            <dt>W-9 received</dt>
            <dd>{showDay(tax.w9_day)}</dd>
          </div>
        )}
      </dl>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      {editing && <TaxDialog id={id} {...data} onClose={() => setEditing(false)} />}
    </section>
  );
}

/** The taxpayer number, and a button for admins to see all of it. */
export function useTin(id: number, tax?: VendorTaxInfo) {
  const { path } = useLedger();
  const { isAdmin } = useRights();
  const [full, setFull] = useState("");
  const [problem, setProblem] = useState("");
  // One that was changed since it was shown is masked again.
  const same = full.slice(-4) === tax?.tin.slice(-4);
  const button = isAdmin && tax?.has_tin && (
    <button
      type="button"
      className="button button-quiet"
      onClick={() => {
        setProblem("");
        if (full && same) return setFull("");
        post<{ tin: string }>(`${path}/1099-numbers?party=${id}`).then(
          (found) => setFull(found.tin),
          (error: unknown) => setProblem(explain(error)),
        );
      }}
    >
      {full && same ? "Mask number" : "Show full number"}
    </button>
  );
  return { tin: full && same ? full : (tax?.tin ?? ""), button, problem };
}

export function TaxDialog({ id, tax, classes, onClose }: Loaded & { id: number; onClose: () => void }) {
  const { path, reload } = useLedger();
  const [typed, setTyped] = useState({ ...tax, w9_day: tax.w9_day ?? "", tin: "" });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  return (
    <Dialog
      title="Tax details for 1099s"
      action="Save"
      onSubmit={async () => {
        const { class: kind, has_tin: _, ...rest } = typed;
        await post(`${path}/parties/${id}/tax`, { ...rest, kind, w9_day: typed.w9_day || null });
        reload();
      }}
      onClose={onClose}
    >
      <p className="hint">
        Copy these from the vendor's Form W-9, which is at{" "}
        <a href="https://www.irs.gov/formw9" target="_blank" rel="noreferrer">
          irs.gov/formw9
        </a>
        .
      </p>
      <Pick
        label="What you pay them for"
        hint="Goods, freight, phone service, storage, and rent paid to a property manager are never on a 1099."
        value={typed.box}
        onChange={(box) => change({ box })}
      >
        <option value="">Not decided</option>
        {Object.entries(PAID_FOR).map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
      </Pick>
      <Field label="Name on tax forms" value={typed.name} onChange={(name) => change({ name })} />
      <Pick
        label="Kind of vendor"
        hint="Corporations only get a 1099 for medical payments and legal services."
        value={typed.class}
        onChange={(kind) => change({ class: kind })}
      >
        <option value="">No W-9 yet</option>
        {Object.entries(classes).map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
      </Pick>
      <Check label="They are an attorney or a law firm" checked={typed.attorney} onChange={(attorney) => change({ attorney })} />
      <div className="pair">
        <Pick label="Kind of number" value={typed.tin_kind} onChange={(kind) => change({ tin_kind: kind as "ein" | "ssn" })}>
          <option value="ein">EIN</option>
          <option value="ssn">Social Security number or ITIN</option>
        </Pick>
        <Field
          label="Taxpayer number"
          inputMode="numeric"
          autoComplete="off"
          maxLength={11}
          placeholder={typed.tin_kind === "ssn" ? "123-45-6789" : "12-3456789"}
          hint={
            tax.has_tin
              ? typed.tin_kind === tax.tin_kind
                ? `Leave it empty to keep ${tax.tin}.`
                : "Enter the number. The one on file is of the other kind."
              : "Stored encrypted, and masked until an admin shows it."
          }
          value={typed.tin}
          onChange={(tin) => change({ tin })}
        />
      </div>
      <PlaceFields value={typed} onChange={change} />
      <div className="pair">
        <Field label="W-9 received on" type="date" value={typed.w9_day} onChange={(day) => change({ w9_day: day })} />
        <Field
          label="Tipped occupation code"
          maxLength={3}
          inputMode="numeric"
          hint="Only if they get cash tips."
          value={typed.tip_code}
          onChange={(code) => change({ tip_code: code })}
        />
      </div>
    </Dialog>
  );
}
