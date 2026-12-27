import { useState } from "react";
import { Select } from "../budget/Controls";
import { Dialog } from "../budget/Dialog";
import { post } from "../api";
import { useSubmit } from "../useSubmit";
import { Go, useLedger } from "./context";
import { period, showDay } from "./days";
import { DayInput, Head } from "./Parts";

const MONTHS = "January February March April May June July August September October November December".split(" ");

export function SetupView() {
  const { path, basics, reload } = useLedger();
  const { settings } = basics;
  const [company, setCompany] = useState(settings.company);
  const [month, setMonth] = useState(settings.fiscal_month);
  const [closed, setClosed] = useState(settings.closed_through ?? "");
  const [saved, setSaved] = useState("");
  const [removing, setRemoving] = useState(false);
  const { busy, error, submit } = useSubmit();
  const lastMonth = period("last-month", basics.today, 1).last;

  function save(day: string) {
    setSaved("");
    return submit(async () => {
      await post(`${path}/settings`, { company, fiscal_month: month, closed_through: day || null });
      setClosed(day);
      setSaved("Saved.");
      reload();
    });
  }

  return (
    <>
      <Head title="Setup" detail={basics.can_set_up ? undefined : "Only admins can change the company and closed months."} />
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void save(closed);
        }}
      >
        <fieldset className="plan-card" disabled={!basics.can_set_up || busy}>
          <h3>Company</h3>
          <div className="plan-bar">
            <label className="pick grow">
              <span className="pick-label">Name on invoices and reports</span>
              <input
                className="input"
                required
                maxLength={200}
                value={company}
                onChange={(event) => setCompany(event.target.value)}
              />
            </label>
            <Select label="Fiscal year starts in" value={month} onChange={(next) => setMonth(Number(next))}>
              {MONTHS.map((name, index) => (
                <option key={name} value={index + 1}>
                  {name}
                </option>
              ))}
            </Select>
          </div>
          <h3>Closed months</h3>
          <p className="hint">
            {settings.closed_through
              ? `Nothing dated through ${showDay(settings.closed_through)} can be added, changed or voided.`
              : "Close a month once its numbers are final. Then nothing in it can be added, changed or voided."}
          </p>
          <div className="plan-bar">
            <DayInput label="Closed through" value={closed} onChange={setClosed} />
            {(!settings.closed_through || settings.closed_through < lastMonth) && (
              <button type="button" className="button button-quiet" onClick={() => void save(lastMonth)}>
                Close through {showDay(lastMonth)}
              </button>
            )}
            {settings.closed_through && (
              <button type="button" className="button button-quiet" onClick={() => void save("")}>
                Reopen everything
              </button>
            )}
          </div>
          <p className="error" role="alert">
            {error}
          </p>
          <p className="saved" role="status">
            {saved}
          </p>
          <div>
            <button className="button">Save</button>
          </div>
        </fieldset>
      </form>
      <section className="plan-card">
        <h3>Accounts</h3>
        <p className="hint">
          The accounts everything is posted to are in the <Go view="accounts">chart of accounts</Go>.
        </p>
      </section>
      {basics.has_example && (
        <section className="plan-card">
          <h3>Example numbers</h3>
          <p className="hint">Removes the made-up company's transactions, customers and vendors. What you entered stays.</p>
          <div>
            <button type="button" className="button button-quiet" onClick={() => setRemoving(true)}>
              Remove example numbers
            </button>
          </div>
        </section>
      )}
      {removing && (
        <Dialog
          title="Remove the example numbers?"
          action="Remove"
          onSubmit={() => post(`${path}/example/remove`).then(reload)}
          onClose={() => setRemoving(false)}
        >
          <p>This includes example transactions that you changed, and reconciliations you tried on them. You can add the example again once the books are empty.</p>
        </Dialog>
      )}
    </>
  );
}
