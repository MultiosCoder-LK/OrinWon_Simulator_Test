import { useState } from "react";
import { post } from "../api";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { Go, usePay } from "./context";
import { Ask, Check, Field, Pick } from "./Parts";
import type { Accounts } from "./types";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

/** Pay periods, how time is counted, and where paychecks are paid from. */
export function SettingsView() {
  const { path, basics, revision, reload } = usePay();
  const { settings } = basics;
  const { data } = useLoaded<Accounts>(`${path}/accounts`, revision);
  const [typed, setTyped] = useState({
    ...settings,
    pay_delay: String(settings.pay_delay),
    weekly_overtime: String(settings.weekly_overtime),
    daily_overtime: String(settings.daily_overtime ?? ""),
    daily_double: String(settings.daily_double ?? ""),
  });
  const [saved, setSaved] = useState("");
  const { busy, error, submit } = useSubmit();
  const change = (changes: Partial<typeof typed>) => {
    setSaved("");
    setTyped((before) => ({ ...before, ...changes }));
  };
  const counted = typed.frequency === "weekly" || typed.frequency === "biweekly";
  return (
    <>
      <form
        className="record"
        onSubmit={(event) => {
          event.preventDefault();
          void submit(async () => {
            await post(`${path}/settings`, { ...typed, pay_delay: Number(typed.pay_delay) });
            setSaved("Saved.");
            reload();
          });
        }}
      >
        <Head title="Setup" detail="Timekeeping and Payroll share these settings.">
          <button className="button" disabled={busy}>
            Save
          </button>
        </Head>
        <p className="error" role="alert">
          {error}
        </p>
        <p className="saved" role="status">
          {saved}
        </p>
        <section className="plan-card">
          <h3>Pay periods</h3>
          <div className="fields">
            <Pick
              label="People are paid"
              value={typed.frequency}
              onChange={(frequency) => change({ frequency: frequency as typeof typed.frequency })}
            >
              <option value="weekly">Every week</option>
              <option value="biweekly">Every two weeks</option>
              <option value="semimonthly">Twice a month, on the 15th and the last day</option>
              <option value="monthly">Every month</option>
            </Pick>
            {counted && (
              <Field
                label="A day that a period starts on"
                type="date"
                required
                value={typed.anchor}
                onChange={(anchor) => change({ anchor })}
              />
            )}
            <Field
              label="Days from the end to pay day"
              type="number"
              min={0}
              max={30}
              required
              value={typed.pay_delay}
              onChange={(pay_delay) => change({ pay_delay })}
            />
            <Pick
              label="Paid from"
              value={typed.bank_account_id ?? ""}
              onChange={(id) => change({ bank_account_id: id ? Number(id) : null })}
            >
              <option value="">The first bank account</option>
              {data?.accounts
                .filter((account) => account.type === "bank")
                .map((account) => (
                  <option key={account.id} value={account.id}>
                    {account.number} {account.name}
                  </option>
                ))}
            </Pick>
          </div>
        </section>
        <section className="plan-card">
          <h3>Counting time</h3>
          <div className="fields">
            <Pick label="The workweek starts on" value={typed.week_start} onChange={(day) => change({ week_start: Number(day) })}>
              {DAYS.map((name, index) => (
                <option key={name} value={index}>
                  {name}
                </option>
              ))}
            </Pick>
            <Pick label="Round punches to" value={typed.rounding} onChange={(to) => change({ rounding: Number(to) })}>
              <option value={0}>The minute</option>
              <option value={5}>5 minutes</option>
              <option value={6}>6 minutes</option>
              <option value={15}>15 minutes</option>
            </Pick>
            <Field
              label="Overtime after hours a week"
              inputMode="decimal"
              required
              value={typed.weekly_overtime}
              onChange={(weekly_overtime) => change({ weekly_overtime })}
            />
            <Field
              label="Overtime after hours a day"
              inputMode="decimal"
              hint="Only some states need this. Empty means never."
              value={typed.daily_overtime}
              onChange={(daily_overtime) => change({ daily_overtime })}
            />
            <Field
              label="Double time after hours a day"
              inputMode="decimal"
              hint="Empty means never."
              value={typed.daily_double}
              onChange={(daily_double) => change({ daily_double })}
            />
          </div>
          <Check
            label="The seventh day worked in a workweek is overtime, and double time after 8 hours"
            checked={typed.seventh_day}
            onChange={(seventh_day) => change({ seventh_day })}
          />
          <p className="hint">
            These count for everyone. Extra pay for nights, hazards, weekends or some agreements is under <Go view="types">Pay types</Go>.
          </p>
        </section>
      </form>
      {basics.has_example && (
        <section className="plan-card">
          <h3>Example team</h3>
          <p className="hint">
            Removes the made-up team with its hours, pay runs and journal entries. What you entered stays, and so do accounts that were
            created in the ledger.
          </p>
          <div>
            <Ask
              label="Remove example team"
              title="Remove the example team?"
              action="Remove"
              onYes={() => post(`${path}/example/remove`).then(reload)}
            >
              This also deletes what the example posted to the ledger. You can add the example again once there are no employees.
            </Ask>
          </div>
        </section>
      )}
    </>
  );
}
