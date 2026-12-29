import { useEffect, useState } from "react";
import { Link } from "react-router";
import { explain, post, type PageCard, type Section } from "../api";
import "../budget/budget.css";
import { Switch } from "../budget/Controls";
import { showDay } from "../ledger/days";
import "../ledger/ledger.css";
import { StateTaxes, W4Fields } from "../payroll/EmployeesView";
import { Pick } from "../payroll/Parts";
import "../payroll/payroll.css";
import { useLoaded } from "../useLoaded";
import { Benefits } from "./Benefits";
import "./calculator.css";
import { Earnings } from "./Earnings";
import { ResultPanel } from "./ResultPanel";
import { blank, from } from "./start";
import type { Basics, Person, Result, Typed } from "./types";

const TABS = { earnings: "Earnings", federal: "Federal taxes", state: "State and local taxes", benefits: "Benefits" };
type Tab = keyof typeof TABS;

/** Works out a paycheck from someone's record or from typed numbers. Nothing here is saved. */
export function CalculatorPage({ section, page, path }: { section: Section; page: PageCard; path: string }) {
  const { data: basics, error } = useLoaded<Basics>(`${path}/basics`);
  return (
    <div className="plan ledger payroll calculator">
      <header className="ledger-head">
        <p className="crumb">
          <Link to={`/${section.slug}`}>{section.name}</Link>
        </p>
        <h1>{page.name}</h1>
      </header>
      {error && <p>{explain(error)}</p>}
      {basics && <Whose basics={basics} path={path} />}
    </div>
  );
}

function Whose({ basics, path }: { basics: Basics; path: string }) {
  const { sees_everyone, me, employees } = basics;
  const [id, setId] = useState(me);
  return (
    <>
      <div className="plan-bar">
        {sees_everyone && (
          <div className="whose">
            <Pick label="Whose paycheck" value={id ?? ""} onChange={(next) => setId(next ? Number(next) : null)}>
              <option value="">What if: type any numbers</option>
              {employees.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.name} ({row.number}){row.id === me ? ", me" : ""}
                </option>
              ))}
            </Pick>
          </div>
        )}
        {!sees_everyone && me !== null && (
          <Switch
            label="Start from"
            value={id === null ? "blank" : "mine"}
            options={{ mine: "My pay", blank: "What if" }}
            onChange={(next) => setId(next === "mine" ? me : null)}
          />
        )}
        {!sees_everyone && me === null && (
          <p className="hint">Type any numbers. To start from your own pay, an admin has to connect your login to you as an employee.</p>
        )}
      </div>
      {id === null ? (
        <Calculator key="blank" basics={basics} path={path} start={blank(basics)} />
      ) : (
        <FromRecord key={id} id={id} basics={basics} path={path} />
      )}
    </>
  );
}

function FromRecord({ id, basics, path }: { id: number; basics: Basics; path: string }) {
  const { data, error } = useLoaded<Person>(`${path}/employees/${id}`);
  if (error) return <p>{explain(error)}</p>;
  return data ? <Calculator basics={basics} path={path} start={from(basics, data)} name={data.employee.name} /> : null;
}

function Calculator({ basics, path, start, name }: { basics: Basics; path: string; start: Typed; name?: string }) {
  const [original] = useState(start);
  const [typed, setTyped] = useState(original);
  const [tab, setTab] = useState<Tab>("earnings");
  const change = (changes: Partial<Typed>) => setTyped((before) => ({ ...before, ...changes }));
  const { result, message } = useResult(path, typed);
  const isChanged = typed !== original;

  return (
    <>
      <div className="from-record">
        <p className="hint">
          {name
            ? isChanged
              ? `A what-if that started from ${name}'s record. Nothing here changes Populus or Payroll.`
              : `Pay, tax forms and benefits of ${name} for the pay day ${showDay(original.pay_day)}. Change anything to see what would happen.`
            : "Nothing you type here is saved."}
        </p>
        {isChanged && (
          <button type="button" className="text-button" onClick={() => setTyped(original)}>
            {name ? "Back to the record" : "Start over"}
          </button>
        )}
      </div>
      <div className="calculator-sides">
        <form className="plan-card" aria-label="What the paycheck is worked out from" onSubmit={(event) => event.preventDefault()}>
          <div className="subtabs" role="group" aria-label="Parts of the paycheck">
            {(Object.entries(TABS) as [Tab, string][]).map(([key, label]) => (
              <button key={key} type="button" aria-pressed={key === tab} onClick={() => setTab(key)}>
                {label}
              </button>
            ))}
          </div>
          {tab === "earnings" && <Earnings typed={typed} change={change} basics={basics} />}
          {tab === "federal" && (
            <>
              <h3>Form W-4, from 2020 or later</h3>
              <W4Fields typed={typed} change={change} filings={basics.filings} />
            </>
          )}
          {tab === "state" && (
            <>
              <h3>Where the work is</h3>
              <div className="fields">
                <Pick label="State" value={typed.state} onChange={(state) => change({ state, places: [], state_percent: "" })}>
                  <option value="">Federal taxes only</option>
                  {basics.states.map((code) => (
                    <option key={code} value={code}>
                      {basics.places.find((place) => place.code === code.toLowerCase())?.name ?? code}
                    </option>
                  ))}
                </Pick>
              </div>
              <StateTaxes typed={typed} change={change} places={basics.places} />
            </>
          )}
          {tab === "benefits" && <Benefits typed={typed} change={change} basics={basics} />}
        </form>
        <ResultPanel result={result} message={message} typed={typed} />
      </div>
    </>
  );
}

const PAUSE_MS = 250;

/** Works it out shortly after typing stops. The last good result stays up. */
function useResult(path: string, typed: Typed) {
  const [result, setResult] = useState<Result>();
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (!typed.pay_day) {
      setMessage("Choose a pay day.");
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      const allowances = Math.min(99, Math.max(0, Math.trunc(Number(typed.state_allowances) || 0)));
      post<Result>(`${path}/calculate`, { ...typed, state_allowances: allowances }, controller.signal).then(
        (found) => {
          setResult(found);
          setMessage("");
        },
        (error: unknown) => !controller.signal.aborted && setMessage(explain(error)),
      );
    }, PAUSE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [path, typed]);

  return { result, message };
}
