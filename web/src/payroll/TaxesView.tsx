import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount, plain } from "../ledger/amounts";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { usePay } from "./context";
import { Ask, Check, Field, Pick } from "./Parts";
import { CreditReductions, EmployerRates, PlaceTaxes } from "./PlaceTaxes";
import { TaxUpdate } from "./TaxUpdate";
import type { LocalTax, Taxes } from "./types";

const FEDERAL: [string, string, "percent" | "money"][] = [
  ["social_security", "Social Security, each from employee and employer", "percent"],
  ["social_security_cap", "Social Security on wages up to", "money"],
  ["medicare", "Medicare, each from employee and employer", "percent"],
  ["extra_medicare", "Additional Medicare, from the employee", "percent"],
  ["extra_medicare_from", "Additional Medicare on wages over", "money"],
  ["unemployment", "Federal unemployment, after the full state credit", "percent"],
  ["unemployment_cap", "Federal unemployment on wages up to", "money"],
  ["supplemental", "Income tax on bonuses and commissions", "percent"],
  ["retirement_limit", "Most an employee can put into a 401(k)", "money"],
  ["fsa_limit", "Most for a health FSA", "money"],
  ["dependent_care_limit", "Most for a dependent care FSA", "money"],
  ["hsa_self_limit", "Most for an HSA, self-only coverage", "money"],
  ["hsa_family_limit", "Most for an HSA, family coverage", "money"],
];

/** Federal, state and local taxes by year, and others that admins add. */
export function TaxesView() {
  const { path, revision, reload } = usePay();
  const { data, error } = useLoaded<Taxes>(`${path}/taxes`, revision);
  const [editing, setEditing] = useState<LocalTax | "new">();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <TaxUpdate />
      <EmployerRates taxes={data} />
      <PlaceTaxes taxes={data} />
      <Head
        title="Other taxes"
        detail="Add a tax with one rate that isn't built in, such as a city's. It counts for the employees who work in its state."
      >
        <button data-writes type="button" className="button" onClick={() => setEditing("new")}>
          New tax
        </button>
      </Head>
      {data.local.length === 0 ? (
        <p className="empty">None yet.</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">State</th>
                <th scope="col">Paid by</th>
                <th className="number">Rate</th>
                <th className="number">On wages up to</th>
                <th scope="col">Since</th>
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {data.local.map((tax) => (
                <tr key={tax.id} className={tax.active ? undefined : "is-inactive"}>
                  <td>
                    {tax.name}
                    {!tax.active && " (inactive)"}
                  </td>
                  <td>{tax.state || "Everyone"}</td>
                  <td>{tax.payer === "employee" ? "Employee" : "Employer"}</td>
                  <td className="number">{tax.rates[0]?.percent}%</td>
                  <td className="number">{tax.rates[0]?.wage_cap ? amount(tax.rates[0].wage_cap) : "No limit"}</td>
                  <td>{tax.rates[0]?.year}</td>
                  <td>
                    <div className="item-actions">
                      <button data-writes type="button" className="text-button" onClick={() => setEditing(tax)}>
                        Edit
                      </button>
                      <Ask
                        label="Delete"
                        title={`Delete ${tax.name}?`}
                        action="Delete"
                        className="text-button"
                        onYes={() => post(`${path}/taxes/${tax.id}/delete`).then(reload)}
                      >
                        One that is on a paycheck can't be deleted. Make it inactive instead.
                      </Ask>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Head title="Federal taxes" detail="From the IRS and the Social Security Administration. Income tax follows Publication 15-T." />
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">What</th>
              {data.federal.map((year) => (
                <th key={year.year} className="number">
                  {year.year}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {FEDERAL.map(([key, name, kind]) => (
              <tr key={key}>
                <td className="wrap">{name}</td>
                {data.federal.map((year) => (
                  <td key={year.year} className="number">
                    {kind === "money" ? amount(year[key]!) : `${+(year[key]! * 100).toFixed(3)}%`}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <CreditReductions taxes={data} />
      {editing && <TaxDialog tax={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

function TaxDialog({ tax, onClose }: { tax?: LocalTax; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const [typed, setTyped] = useState({
    name: tax?.name ?? "",
    state: tax?.state ?? "",
    payer: tax?.payer ?? "employer",
    base: tax?.base ?? "fica",
    active: tax?.active ?? true,
    year: String(tax?.rates[0]?.year ?? basics.today.slice(0, 4)),
    percent: plain(tax?.rates[0]?.percent ?? 0, 4),
    wage_cap: plain(tax?.rates[0]?.wage_cap ?? 0),
  });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  return (
    <Dialog
      title={tax ? "Edit tax" : "New tax"}
      action="Save"
      onSubmit={() => post(`${path}/taxes${tax ? `/${tax.id}` : ""}`, { ...typed, year: Number(typed.year) }).then(reload)}
      onClose={onClose}
    >
      <Field
        label="Name"
        required
        autoFocus
        maxLength={30}
        placeholder="Columbus city tax"
        value={typed.name}
        onChange={(name) => change({ name })}
      />
      <div className="pair">
        <Pick label="For people who work in" value={typed.state} onChange={(state) => change({ state })}>
          <option value="">Anywhere</option>
          {basics.states.map((state) => (
            <option key={state}>{state}</option>
          ))}
        </Pick>
        <Pick label="Paid by" value={typed.payer} onChange={(payer) => change({ payer: payer as LocalTax["payer"] })}>
          <option value="employer">The employer</option>
          <option value="employee">The employee</option>
        </Pick>
      </div>
      <Pick label="On which wages" value={typed.base} onChange={(base) => change({ base: base as LocalTax["base"] })}>
        <option value="fica">Those for Social Security, usual for unemployment and disability</option>
        <option value="income">Those for federal income tax, usual for income taxes</option>
      </Pick>
      <div className="pair">
        <Field label="Rate in %" required inputMode="decimal" value={typed.percent} onChange={(percent) => change({ percent })} />
        <Field label="On wages per year up to" inputMode="decimal" value={typed.wage_cap} onChange={(wage_cap) => change({ wage_cap })} />
      </div>
      <Field
        label="From the year"
        required
        type="number"
        min={2000}
        max={2100}
        hint="Change it to add next year's rate and keep this one."
        value={typed.year}
        onChange={(year) => change({ year })}
      />
      {tax && <Check label="In use" checked={typed.active} onChange={(active) => change({ active })} />}
    </Dialog>
  );
}
