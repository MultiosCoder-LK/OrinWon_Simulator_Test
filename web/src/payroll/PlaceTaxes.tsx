import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { useView } from "../ledger/context";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { usePay } from "./context";
import { Ask, Field, Pick, Problems, stamp } from "./Parts";
import type { Figure, Figures, PlaceTaxes as Place, Rows, Taxes, TaxTopic } from "./types";

const FILINGS: Record<string, string> = {
  single: "Single",
  joint: "Married filing jointly",
  separate: "Married filing separately",
  head: "Head of household",
};
/** What each figure is, and whether it is dollars or a percentage. Rows have a kind for each column. */
const NAMES: Record<string, [string, ...("$" | "%" | "x" | "#")[]]> = {
  rates: ["Brackets", "$", "%", "$"],
  brackets: ["Brackets", "$", "%", "$"],
  std: ["Standard deduction", "$"],
  base: ["Personal exemption", "$"],
  allow: ["Each allowance", "$"],
  allow_by_wages: ["Each dependent, by yearly wages", "$", "$"],
  allow_credit: ["Tax credit for each allowance", "$"],
  allow_limit: ["Allowances count up to yearly wages of", "$"],
  allow_none_over: ["No allowances on yearly wages over", "$"],
  add_under: ["Added on yearly wages under", "$", "$"],
  credit: ["Tax credit", "$"],
  credit_slide: ["Credit shrinks"],
  default_credit: ["Tax credit without a state form", "$"],
  low_income: ["No tax on yearly wages up to", "$"],
  fica_cap: ["Social Security and Medicare deducted up to", "$"],
  federal: ["Federal income tax deducted"],
  std_percent: ["Deduction for those with allowances"],
  std_slide: ["Deduction shrinks"],
  std_steps: ["Deduction shrinks in steps"],
  whole_top: ["One rate on everything, for taxable wages from", "$", "%"],
  elected: ["Rate that employees choose"],
  default: ["Without a choice", "%"],
  options: ["Choices", "%"],
  start: ["On yearly wages over", "$"],
  rate: ["Percent", "%"],
  percent: ["Percent of wages", "%"],
  max: ["Highest", "$"],
  per: ["For every", "$"],
  less: ["Less by", "$"],
  min: ["Lowest", "$"],
  cap: ["On yearly wages up to", "$", "$"],
  steps: ["Tables by yearly wages"],
  exemption: ["Exemption", "$", "$"],
  phase: ["Added as the lowest rate phases out", "$", "$"],
  recapture: ["Added to recapture lower rates", "$", "$"],
  employee: ["Employee pays", "%"],
  employer: ["Employer pays", "%"],
  employer_cap: ["Employer pays on yearly wages up to", "$"],
  week_cap: ["On weekly wages up to", "$"],
  week_max: ["Most per week", "$"],
  year_max: ["Most per year", "$"],
  employer_from: ["Employer pays from this many employees", "#"],
  employee_from: ["Employees pay from this many employees", "#"],
  social_security_cap: ["Social Security on wages up to", "$"],
  retirement_limit: ["Most an employee can put into a 401(k)", "$"],
  fsa_limit: ["Most for a health FSA", "$"],
  dependent_care_limit: ["Most for a dependent care FSA", "$"],
  hsa_self_limit: ["Most for an HSA, self-only coverage", "$"],
  hsa_family_limit: ["Most for an HSA, family coverage", "$"],
  table_deduction: ["Standard deduction in the withholding tables", "$"],
  table_allowance: ["Taken off without the box in step 2 of Form W-4", "$"],
  medicare: ["Medicare, each from employee and employer", "%"],
  extra_medicare: ["Additional Medicare, from the employee", "%"],
  extra_medicare_from: ["Additional Medicare on wages over", "$"],
  unemployment_cap: ["Federal unemployment on wages up to", "$"],
  supplemental: ["Bonuses and commissions", "%"],
  supplemental_high: ["Bonuses and commissions past a high amount", "%"],
  supplemental_high_from: ["That amount", "$"],
  standard: ["Standard deduction", "$"],
  personal: ["Personal exemption or credit", "$"],
  dependent: ["Each dependent", "$"],
  resident: ["People who live there", "%"],
  nonresident: ["People who only work there", "%"],
  resident_of_state_tax: ["Residents, as a share of their state tax", "%"],
  month_employee: ["Employee pays per month", "$"],
  month_employer: ["Employer pays per month", "$"],
  month_from: ["In months with wages of at least", "$"],
  year_from: ["Only on yearly pay from", "$"],
  new: ["New employers", "%"],
  later: ["Changes during the year"],
};
/** Names that mean something else within a topic or a group. */
const SPECIAL: Record<string, [string, ...("$" | "%" | "x" | "#")[]]> = {
  "federal.social_security": ["Social Security, each from employee and employer", "%"],
  "federal.unemployment": ["Federal unemployment, after the full state credit", "%"],
  "unemployment.base": ["Wage base per employee", "$"],
  "unemployment.min": ["Lowest rate", "%"],
  "unemployment.max": ["Highest rate", "%"],
  "steps.credit": ["Tax credit, as a part of the tax", "$", "x"],
  "federal.cap": ["Up to, by yearly wages", "$", "$"],
  "std_slide.rate": ["Percent of the wages over that", "%"],
  "credit_slide.rate": ["Percent of the wages over that", "%"],
};
const HIDDEN = new Set(["note", "missing", "source", "sources", "new_note"]);

type Kind = [string, ...string[]];

function kindOf(name: string, parent: string): Kind {
  if (parent === "reductions") return [name, "%"];
  return SPECIAL[`${parent}.${name}`] ?? (FILINGS[name] ? [FILINGS[name]] : (NAMES[name] ?? [name]));
}

const DOLLARS = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

function show(value: number | null, kind: string | undefined): string {
  if (value === null) return "–";
  if (kind === "%") return `${+value.toFixed(5)}%`;
  if (kind === "$") return `$${DOLLARS.format(value)}`;
  return DOLLARS.format(value);
}

const isRows = (value: Figure): value is Rows => Array.isArray(value) && Array.isArray(value[0]);

function RowsTable({ rows, kinds, title }: { rows: Rows; kinds: string[]; title: string }) {
  return (
    <table className="brackets">
      <caption>{title}</caption>
      <thead>
        <tr>
          <th className="number">Over</th>
          <th className="number">{kinds[1] === "%" ? "Rate" : kinds[1] === "x" ? "Part" : "Amount"}</th>
          {rows[0]!.length > 2 && <th className="number">Tax up to there</th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, index) => (
          <tr key={index}>
            {row.map((value, column) => (
              <td key={column} className="number">
                {show(value, kinds[column])}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Figures of any shape: amounts as a list, brackets as tables, and long tables folded away. */
export function ShowFigures({ figures, parent }: { figures: Figures; parent: string }) {
  return Object.entries(figures).map(([name, value]) => {
    if (HIDDEN.has(name) || typeof value === "boolean" || typeof value === "string") return null;
    const [title, ...kinds] = kindOf(name, parent);
    if (value === null || typeof value === "number") {
      if (value === null && !["min", "max", "new"].includes(name)) return null;
      return (
        <p key={name} className="figure">
          <span>{title}</span> <strong>{value === null ? "Not published" : show(value, kinds[0])}</strong>
        </p>
      );
    }
    if (isRows(value)) return <RowsTable key={name} rows={value} kinds={kinds} title={title} />;
    if (Array.isArray(value)) {
      return (
        <p key={name} className="figure">
          <span>{title}</span>{" "}
          <strong>{(value as number[]).map((each, index) => show(each, kinds[index] ?? kinds[0])).join(", ")}</strong>
        </p>
      );
    }
    const order = Object.keys(FILINGS);
    const filings = Object.entries(value).sort(([one], [other]) => order.indexOf(one) - order.indexOf(other));
    if (filings.length > 0 && filings.every(([filing]) => FILINGS[filing])) {
      if (!isRows(filings[0]![1])) {
        return (
          <p key={name} className="figure">
            <span>{title}</span>{" "}
            <strong>
              {filings.map(([filing, each]) => `${FILINGS[filing]} ${show(each as number, kinds[0])}`).join(", ")}
            </strong>
          </p>
        );
      }
      const tables = (
        <div className="bracket-tables">
          {filings.map(([filing, rows]) => (
            <RowsTable key={filing} rows={rows as Rows} kinds={kinds} title={FILINGS[filing]!} />
          ))}
        </div>
      );
      return (filings[0]![1] as Rows).length > 12 || parent === "steps" ? (
        <details key={name}>
          <summary>{title}</summary>
          {tables}
        </details>
      ) : (
        <div key={name}>
          <h4>{title}</h4>
          {tables}
        </div>
      );
    }
    return (
      <div key={name} className="figure-group">
        <h4>{/^\d\d-\d\d$/.test(name) ? `From ${name.replace("-", "/")}` : title}</h4>
        <ShowFigures figures={value as Figures} parent={name === "later" || parent === "later" ? "" : name} />
      </div>
    );
  });
}

function Sources({ links }: { links: [string, string][] }) {
  if (links.length === 0) return null;
  return (
    <p className="hint sources">
      From{" "}
      {links.map(([title, url], index) => (
        <span key={url + index}>
          {index > 0 && ", "}
          <a href={url} target="_blank" rel="noreferrer">
            {title}
          </a>
        </span>
      ))}
    </p>
  );
}

/** Look up any state, county or city by year, and correct what payroll uses. */
export function PlaceTaxes({ taxes }: { taxes: Taxes }) {
  const { path, basics, revision } = usePay();
  const view = useView();
  const year = Number(view.get("year")) || Number(basics.today.slice(0, 4));
  const code = view.get("place") || taxes.states_used[0]?.toLowerCase() || "us";
  const { data, error } = useLoaded<Place>(`${path}/tax-figures/${code}/${year}`, revision);
  const state = taxes.places.find((place) => place.code === code || place.local.some((local) => local.code === code));
  const last = Math.max(2027, Number(basics.today.slice(0, 4)) + 1);
  return (
    <>
      <Head title="Tax figures" detail="Brackets, unemployment and local taxes by place and year, each with its source." />
      <div className="fields">
        <Pick label="Place" value={state?.code ?? "us"} onChange={(place) => view.set({ place })}>
          {taxes.places.map((place) => (
            <option key={place.code} value={place.code}>
              {place.name}
            </option>
          ))}
        </Pick>
        {state && state.local.length > 0 && (
          <Pick label="City, county or district" value={code} onChange={(place) => view.set({ place })}>
            <option value={state.code}>The whole state</option>
            {state.local.map((place) => (
              <option key={place.code} value={place.code}>
                {place.name}
              </option>
            ))}
          </Pick>
        )}
        <Pick label="Year" value={year} onChange={(chosen) => view.set({ year: chosen })}>
          {Array.from({ length: last - 2019 }, (_, index) => last - index).map((each) => (
            <option key={each}>{each}</option>
          ))}
        </Pick>
      </div>
      {error && <p>{explain(error)}</p>}
      {data && (
        <>
          {data.none && <p className="empty">{data.name} has no income tax on wages.</p>}
          {!data.none && (code === state?.code || data.law) && <Law place={data} />}
          {data.topics.map((topic) => (
            <Topic key={`${data.place}${topic.topic}${year}`} place={data} topic={topic} />
          ))}
          {state && code !== "us" && state.code === code && (
            <p className="hint">
              {state.local.length > 0
                ? `Built in for ${state.name}: ${state.local.length} local ${state.local.length === 1 ? "tax" : "taxes"}. `
                : `No local wage taxes are built in for ${state.name}. `}
              Add any other below, under Other taxes.
            </p>
          )}
        </>
      )}
    </>
  );
}

function Law({ place }: { place: Place }) {
  const { path, reload } = usePay();
  const { law, name, year } = place;
  if (!law) return <p className="empty">Nothing is published for {year} yet.</p>;
  const amounts = (title: string, by: Record<string, number | null> | null | undefined) =>
    by &&
    Object.values(by).some((value) => value) && (
      <tr>
        <td>{title}</td>
        {Object.keys(FILINGS).map((filing) => (
          <td key={filing} className="number">
            {show(by[filing] ?? null, "$")}
          </td>
        ))}
      </tr>
    );
  return (
    <section className="plan-card tax-topic">
      <div className="card-head">
        <h3>
          Income tax of {name === "Federal" ? "the federal government" : name}, {year}
        </h3>
        {law.changed && (
          <Ask
            label="Undo changes"
            title="Go back to the built-in figures?"
            action="Go back"
            onYes={() => post(`${path}/tax-figures/${place.place}/law/${year}/reset`).then(reload)}
          >
            The figures entered for {year} are removed.
          </Ask>
        )}
      </div>
      <Problems title={`Not published yet for ${year}, or not confirmed`} items={law.missing ?? []} />
      {law.rates && (
        <div className="bracket-tables">
          {Object.keys(FILINGS).map(
            (filing) =>
              law.rates![filing] && <RowsTable key={filing} rows={law.rates![filing]} kinds={["$", "%"]} title={FILINGS[filing]!} />,
          )}
        </div>
      )}
      {(law.standard || law.personal || law.dependent) && (<div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Per year</th>
              {Object.values(FILINGS).map((title) => (
                <th key={title} className="number">
                  {title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {amounts(law.standard_is_federal ? "Standard deduction, the federal one" : "Standard deduction", law.standard)}
            {amounts(law.exemption_is_credit ? "Personal credit" : "Personal exemption", law.personal)}
            {law.dependent ? (
              <tr>
                <td>{law.exemption_is_credit ? "Credit for each dependent" : "Each dependent"}</td>
                {Object.keys(FILINGS).map((filing) => (
                  <td key={filing} className="number">
                    {show(law.dependent!, "$")}
                  </td>
                ))}
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>)}
      {law.note && <p className="hint">{law.note}</p>}
      {law.changed && <Changed about={law.changed} />}
      <Sources links={law.sources ?? []} />
    </section>
  );
}

/** Who changed figures and where they are from, with links that can be opened. */
function Changed({ about }: { about: { source: string; at: string; by: string } }) {
  return (
    <p className="hint sources">
      Changed by {about.by} on {stamp(about.at)}. From{" "}
      {about.source.split(/(https:\/\/\S+)/).map((part, index) =>
        index % 2 ? (
          <a key={index} href={part} target="_blank" rel="noreferrer">
            {part}
          </a>
        ) : (
          part
        ),
      )}
    </p>
  );
}

function Topic({ place, topic }: { place: Place; topic: TaxTopic }) {
  const { path, reload } = usePay();
  const [editing, setEditing] = useState(false);
  const url = `${path}/tax-figures/${place.place}/${topic.topic}/${place.year}`;
  return (
    <section className="plan-card tax-topic">
      <div className="card-head">
        <h3>{topic.title}</h3>
        {topic.changed && (
          <Ask
            label="Undo changes"
            title="Go back to the built-in figures?"
            action="Go back"
            onYes={() => post(`${url}/reset`).then(reload)}
          >
            The figures entered for {place.year} are removed.
          </Ask>
        )}
        {topic.start && (
          <button data-writes type="button" className="button button-quiet" onClick={() => setEditing(true)}>
            {topic.figures ? "Correct" : `Enter ${place.year}`}
          </button>
        )}
      </div>
      {topic.figures ? (
        <ShowFigures figures={topic.figures} parent={topic.topic} />
      ) : (
        <p>
          {topic.topic === "withholding" && place.year < 2026
            ? "The state's formula for this year isn't built in, so payroll uses the brackets above."
            : topic.used
              ? `Nothing for ${place.year} yet. Until it is entered, payroll uses the figures of ${topic.used} and says so on the pay run.`
              : `There are no figures for ${place.year}.`}
        </p>
      )}
      {topic.figures && topic.missing.length > 0 && <p className="hint">Not published yet: {topic.missing.join(", ")}.</p>}
      {topic.figures?.new_note && <p className="hint">New employers: {String(topic.figures.new_note)}.</p>}
      {topic.note && <p className="hint">{topic.note}</p>}
      {topic.changed && <Changed about={topic.changed} />}
      <Sources links={topic.sources} />
      {editing && <FiguresDialog url={url} place={place} topic={topic} onClose={() => setEditing(false)} />}
    </section>
  );
}

type Typed = string | boolean | Typed[] | { [name: string]: Typed };

function toTyped(value: Figure): Typed {
  if (value === null) return "";
  if (typeof value === "number") return String(value);
  if (Array.isArray(value)) return (value as Figure[]).map(toTyped);
  if (typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value)
        .filter(([name]) => !HIDDEN.has(name))
        .map(([name, each]) => [name, toTyped(each)]),
    );
  }
  return value;
}

function toFigures(typed: Typed): Figure {
  if (typeof typed === "string") {
    const text = typed.replace(/[\s,$%]/g, "");
    if (!text) return null;
    const value = Number(text);
    if (Number.isNaN(value)) throw new Error(`${typed} isn't a number.`);
    return value;
  }
  if (Array.isArray(typed)) return typed.map(toFigures) as Figure;
  if (typeof typed === "object") return Object.fromEntries(Object.entries(typed).map(([name, each]) => [name, toFigures(each)]));
  return typed;
}

function EditFigures({
  typed,
  parent,
  onChange,
}: {
  typed: { [name: string]: Typed };
  parent: string;
  onChange: (typed: { [name: string]: Typed }) => void;
}) {
  return Object.entries(typed).map(([name, value]) => {
    if (typeof value === "boolean") return null;
    const [title, ...kinds] = kindOf(name, parent);
    const change = (next: Typed) => onChange({ ...typed, [name]: next });
    if (typeof value === "string") {
      if (value === "" && name === "cap" && parent === "federal") return null;
      const unit = kinds[0] === "%" ? " in %" : "";
      return <Field key={name} label={title + unit} inputMode="decimal" value={value} onChange={change} />;
    }
    if (Array.isArray(value)) {
      if (!Array.isArray(value[0])) {
        return (
          <Field
            key={name}
            label={title}
            value={value.join("; ")}
            hint="Separate them with semicolons."
            onChange={(text) => change(text.split(";").map((each) => each.trim()))}
          />
        );
      }
      const rows = value as string[][];
      return (
        <fieldset key={name} className="edit-rows">
          <legend>{title}</legend>
          {rows.map((row, index) => (
            <div key={index} className="edit-row">
              {row.map((cell, column) => (
                <input
                  key={column}
                  className="input"
                  inputMode="decimal"
                  aria-label={`${title}, row ${index + 1}, ${["over", "rate or amount", "tax up to there"][column]}`}
                  value={cell}
                  onChange={(event) =>
                    change(rows.map((each, at) => (at === index ? each.map((old, spot) => (spot === column ? event.target.value : old)) : each)))
                  }
                />
              ))}
              <button type="button" className="text-button" disabled={rows.length === 1} onClick={() => change(rows.filter((_, at) => at !== index))}>
                Remove
              </button>
            </div>
          ))}
          <button type="button" className="text-button" onClick={() => change([...rows, rows[0]!.map(() => "")])}>
            Add a row
          </button>
        </fieldset>
      );
    }
    const inner = value as { [name: string]: Typed };
    const label = /^\d\d-\d\d$/.test(name) ? `From ${name.replace("-", "/")}` : title;
    const byFiling = Object.keys(inner).every((key) => FILINGS[key]);
    // The kinds of amounts come from the name above the filing statuses.
    return (
      <details key={name} className="edit-group" open={byFiling && typeof Object.values(inner)[0] === "string"}>
        <summary>{label}</summary>
        <EditFigures typed={inner} parent={name === "later" ? "" : name} onChange={change} />
      </details>
    );
  });
}

function FiguresDialog({ url, place, topic, onClose }: { url: string; place: Place; topic: TaxTopic; onClose: () => void }) {
  const { reload } = usePay();
  const [typed, setTyped] = useState(() => toTyped(topic.figures ?? topic.start!) as { [name: string]: Typed });
  const [source, setSource] = useState(topic.changed?.source ?? "");
  return (
    <Dialog
      title={`${place.name}, ${place.year}`}
      action="Save"
      wide
      onSubmit={async () => {
        await post(url, { figures: toFigures(typed), source });
        reload();
      }}
      onClose={onClose}
    >
      <p>
        <strong>{topic.title}</strong>
        {!topic.figures && `. These start as the figures of ${topic.used}.`}
      </p>
      <EditFigures typed={typed} parent={topic.topic} onChange={setTyped} />
      <Field
        label="Where the figures are from"
        required
        maxLength={500}
        hint="A link to the publication, or its name."
        value={source}
        onChange={setSource}
      />
    </Dialog>
  );
}

/** The rate that each state gave this employer, for the states where someone works. */
export function EmployerRates({ taxes }: { taxes: Taxes }) {
  const { path, basics, reload } = usePay();
  const [editing, setEditing] = useState<string>();
  const [typed, setTyped] = useState({ state: "", year: basics.today.slice(0, 4), percent: "" });
  const states = [...new Set([...taxes.states_used, ...Object.keys(taxes.rates)])].sort();
  const names = new Map(taxes.places.map((place) => [place.code.toUpperCase(), place.name]));
  const start = (state: string) => {
    setTyped({ state, year: basics.today.slice(0, 4), percent: String(taxes.rates[state]?.[0]?.percent ?? "") });
    setEditing(state);
  };
  return (
    <>
      <Head
        title="Your unemployment rates"
        detail="Every state gives each employer a rate of its own, in a yearly notice. Without it, state unemployment is left out."
      />
      {states.length === 0 ? (
        <p className="empty">Choose the state where each employee works, and it shows here.</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">State</th>
                <th scope="col">Your rates</th>
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {states.map((state) => (
                <tr key={state}>
                  <td>{names.get(state) ?? state}</td>
                  <td>
                    {taxes.rates[state]?.map((rate) => `${rate.percent}% in ${rate.year}`).join(", ") ?? (
                      <span className="error">Not entered yet</span>
                    )}
                  </td>
                  <td>
                    <div className="item-actions">
                      <button data-writes type="button" className="text-button" onClick={() => start(state)}>
                        Enter a rate
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && (
        <Dialog
          title={`Unemployment rate for ${names.get(editing) ?? editing}`}
          action="Save"
          onSubmit={() =>
            post(`${path}/state-rates/${typed.state}`, { year: Number(typed.year), percent: typed.percent }).then(reload)
          }
          onClose={() => setEditing(undefined)}
        >
          <div className="pair">
            <Field
              label="Rate in %"
              autoFocus
              inputMode="decimal"
              hint="Leave it empty to remove it."
              value={typed.percent}
              onChange={(percent) => setTyped({ ...typed, percent })}
            />
            <Field
              label="Year"
              type="number"
              required
              min={2020}
              max={2100}
              value={typed.year}
              onChange={(year) => setTyped({ ...typed, year })}
            />
          </div>
        </Dialog>
      )}
    </>
  );
}

/** States whose employers owe more federal unemployment tax, with the yearly return. */
export function CreditReductions({ taxes }: { taxes: Taxes }) {
  return (
    <p className="hint">
      Employers in some states owe more federal unemployment tax with the yearly return (Form 940), because the state hasn't
      repaid a loan. Paychecks don't include it:{" "}
      {Object.entries(taxes.reductions)
        .map(([year, states]) => `${year} ${Object.entries(states).map(([state, more]) => `${state} ${+more}%`).join(", ")}`)
        .join("; ")}
      .
    </p>
  );
}

