import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { Go, usePay } from "./context";
import { Notes } from "./LeaveView";
import { Ask, Check, Field, Pick } from "./Parts";
import type { PayType, PayTypeKind, PayTypes } from "./types";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** Extra pay for some hours, such as nights, hazards and weekends, which admins decide. */
export function PayTypesView() {
  const { path, basics, revision, reload } = usePay();
  const { data, error } = useLoaded<PayTypes>(`${path}/pay-types`, revision);
  const [editing, setEditing] = useState<PayType | "new">();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head title="Pay types" detail="Shift differentials, hazard pay, weekend pay and double time, for people who are paid by the hour.">
        <button data-writes type="button" className="button" onClick={() => setEditing("new")}>
          New pay type
        </button>
      </Head>
      {data.types.length === 0 ? (
        <p className="empty">
          No pay types yet. Add one for each kind of extra pay in your union contracts and SCA wage determinations.
        </p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Pays</th>
                <th scope="col">Overtime</th>
                <th scope="col">Since</th>
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {data.types.map((type) => (
                <tr key={type.id} className={type.is_over ? "is-inactive" : undefined}>
                  <td>
                    {type.name}
                    <br />
                    <span className="hint">{data.kinds[type.kind]}</span>
                  </td>
                  <td className="wrap about">
                    {type.rules.map((rule, index) => (
                      <div key={rule.starts} className={index > 0 ? "hint" : undefined}>
                        {type.rules.length > 1 && `From ${showDay(rule.starts)}: `}
                        {rule.words}
                      </div>
                    ))}
                  </td>
                  <td className="wrap about">{type.rules[0]!.is_overtime ? "Takes the place of overtime" : "Raises the overtime rate"}</td>
                  <td>
                    {showDay(type.rules.at(-1)!.starts)}
                    {type.ends && (
                      <>
                        <br />
                        <span className="hint">Through {showDay(type.ends)}</span>
                      </>
                    )}
                  </td>
                  <td>
                    <div className="item-actions">
                      <button data-writes type="button" className="text-button" onClick={() => setEditing(type)}>
                        Edit<span className="visually-hidden"> {type.name}</span>
                      </button>
                      {!type.is_used && (
                        <Ask
                          label="Delete"
                          title={`Delete ${type.name}?`}
                          action="Delete"
                          className="text-button"
                          onYes={() => post(`${path}/pay-types/${type.id}/delete`).then(reload)}
                        >
                          It wasn't exported or chosen on a timecard yet. Open timecards that have it are worked out again without it.
                        </Ask>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <section className="plan-card">
        <h3>How they are paid</h3>
        <ul className="notes">
          <li>
            Shift and hazard pay come on top of the usual rate, and overtime in that week goes up with them, as federal rules require.
          </li>
          <li>
            Weekend, holiday and double time of time and a half or more count as overtime pay already. Someone gets the higher of the two
            rates for an hour, not both.
          </li>
          <li>
            Double time after so many hours a day, for everyone, is in <Go view="settings">Setup</Go>.
          </li>
          <li>
            Agreements and who is under them are in{" "}
            <Go tool="people" view="setup">
              Populus
            </Go>
            .
          </li>
        </ul>
      </section>
      <Notes title="Changes to pay types" notes={data.notes} />
      {editing && (
        <TypeDialog
          type={editing === "new" ? undefined : editing}
          data={data}
          today={basics.today}
          onClose={() => setEditing(undefined)}
        />
      )}
    </>
  );
}

function TypeDialog({ type, data, today, onClose }: { type?: PayType; data: PayTypes; today: string; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const rule = type?.rules[0];
  // A new type counts for all timecards that aren't exported yet.
  const earliest = data.first_day ?? basics.periods.filter((period) => period.last >= today).at(-1)?.first ?? today;
  const [typed, setTyped] = useState({
    name: type?.name ?? "",
    kind: type?.kind ?? ("shift" as PayTypeKind),
    ends: type?.ends ?? "",
    starts: rule?.starts ?? earliest,
    how: rule?.how ?? "percent",
    value: rule ? String(rule.value) : "",
    automatic: rule?.automatic ?? true,
    weekdays: rule?.weekdays ?? [],
    from_time: rule?.from_time ?? "",
    to_time: rule?.to_time ?? "",
    whole_shift: rule?.whole_shift ?? false,
    on_overtime: rule?.on_overtime ?? true,
    agreements: rule?.agreements ?? [],
  });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  const toggle = (list: number[], item: number, on: boolean) => (on ? [...list, item] : list.filter((other) => other !== item));
  const special = typed.kind === "weekend" || typed.kind === "double";
  const times = typed.how === "times" ? Number(typed.value) : typed.how === "percent" ? 1 + Number(typed.value) / 100 : 0;
  const instead = special && times >= 1.5;
  const agreements = data.agreements.filter((one) => one.active || typed.agreements.includes(one.id));

  function pickKind(kind: PayTypeKind) {
    const start: Partial<typeof typed> = type
      ? {}
      : kind === "weekend"
        ? { how: "times", value: "1.5", automatic: true, weekdays: [5, 6], from_time: "", to_time: "" }
        : kind === "double"
          ? { how: "times", value: "2", automatic: false }
          : { how: "percent", value: "", automatic: kind === "shift", weekdays: [] };
    change({ kind, ...start });
  }

  return (
    <Dialog
      title={type ? `Edit ${type.name}` : "New pay type"}
      action="Save"
      wide
      onSubmit={() =>
        post(`${path}/pay-types${type ? `/${type.id}` : ""}`, {
          ...typed,
          ends: typed.ends || null,
          from_time: typed.from_time || null,
          to_time: typed.to_time || null,
        }).then(reload)
      }
      onClose={onClose}
    >
      <div className="pair">
        <Field
          label="Name"
          required
          autoFocus
          maxLength={28}
          placeholder="Night differential"
          value={typed.name}
          onChange={(name) => change({ name })}
        />
        <Pick label="What it is for" value={typed.kind} disabled={type?.is_used} onChange={(kind) => pickKind(kind as PayTypeKind)}>
          {Object.entries(data.kinds).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Pick>
      </div>
      <div className="pair">
        <Pick label="It pays" value={typed.how} onChange={(how) => change({ how: how as typeof typed.how })}>
          <option value="percent">A percentage more</option>
          <option value="amount">Dollars more an hour</option>
          <option value="times">A number of times the usual rate</option>
        </Pick>
        <Field
          label={{ percent: "Percent", amount: "Dollars an hour", times: "Times the usual rate" }[typed.how]}
          required
          inputMode="decimal"
          placeholder={{ percent: "10", amount: "1.50", times: "2" }[typed.how]}
          value={typed.value}
          onChange={(value) => change({ value })}
        />
      </div>
      <Pick
        label="Which hours get it"
        value={typed.automatic ? "auto" : "chosen"}
        onChange={(which) => change({ automatic: which === "auto" })}
      >
        <option value="auto">Found by day and time</option>
        <option value="chosen">Shifts that an admin chooses it for on the timecard</option>
      </Pick>
      {typed.automatic && (
        <>
          <fieldset className="edit-rows">
            <legend>On these days, or on every day without any</legend>
            <div className="check-row">
              {WEEKDAYS.map((name, day) => (
                <Check
                  key={name}
                  label={name}
                  checked={typed.weekdays.includes(day)}
                  onChange={(on) => change({ weekdays: toggle(typed.weekdays, day, on) })}
                />
              ))}
            </div>
          </fieldset>
          <div className="pair">
            <Field label="From" type="time" hint="Empty means the whole day." value={typed.from_time} onChange={(from_time) => change({ from_time })} />
            <Field
              label="To"
              type="time"
              hint="A night that goes past midnight belongs to the day it begins on."
              value={typed.to_time}
              onChange={(to_time) => change({ to_time })}
            />
          </div>
          <Check
            label="If most of a day's work is in that time, pay it for all of that work. Otherwise only the hours in that time get it"
            checked={typed.whole_shift}
            onChange={(whole_shift) => change({ whole_shift })}
          />
        </>
      )}
      {!instead && (
        <Check
          label="Overtime hours get it too"
          checked={typed.on_overtime}
          onChange={(on_overtime) => change({ on_overtime })}
        />
      )}
      <fieldset className="edit-rows">
        <legend>For people under these agreements, or for everyone without any</legend>
        {agreements.length === 0 && <p className="hint">There are no union or SCA agreements in Populus yet.</p>}
        {agreements.map((one) => (
          <Check
            key={one.id}
            label={`${one.name} (${one.kind === "sca" ? "SCA" : "union"})`}
            checked={typed.agreements.includes(one.id)}
            onChange={(on) => change({ agreements: toggle(typed.agreements, one.id, on) })}
          />
        ))}
      </fieldset>
      <div className="pair">
        <Field
          label="It pays this from"
          type="date"
          required
          hint={
            rule
              ? `These rules started on ${showDay(rule.starts)}. Choose a later day for a new contract, and earlier days stay as they were.`
              : data.first_day
                ? `${showDay(data.first_day)} or later, because time before that is exported.`
                : undefined
          }
          value={typed.starts}
          onChange={(starts) => change({ starts })}
        />
        <Field label="Last day" type="date" hint="Empty means it goes on." value={typed.ends} onChange={(ends) => change({ ends })} />
      </div>
      <p className="hint">
        {instead
          ? "At this rate it takes the place of overtime for its hours."
          : special
            ? "Below time and a half, it is added pay that raises the overtime rate."
            : "It is added pay that raises the overtime rate."}{" "}
        Take the rates from your contract or wage determination.
      </p>
    </Dialog>
  );
}
