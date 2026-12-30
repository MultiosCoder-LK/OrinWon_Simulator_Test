import { Check, Search, TriangleAlert, Trash2, X } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { explain, post } from "../api";
import { useLoaded } from "../useLoaded";
import { exact } from "./format";
import { useAsk, useReporting } from "./model";
import type { Custom, FunctionInput, Kind, Wire } from "./types";

type Making = Custom | { kind: Custom["kind"]; table?: string };

interface Checked {
  error: string;
  at: [number, number] | null;
  in_sample: boolean;
  fits: boolean;
  type: string;
  shown: Kind;
  value: Wire;
  rows: Wire[];
}

const TITLES = { measure: "measure", column: "calculated column", function: "function" };
const SAY = {
  measure: "One number for whatever is on the visual, such as a sum or a ratio. It is worked out again for every bar, row and total.",
  column: "A value for every row of a table, to group or filter by.",
  function: "A formula with inputs, to use in other formulas.",
};
const EXAMPLES = {
  measure: "DIVIDE([Net income], [Revenue])",
  column: 'IF(Ledger[Amount] >= 5000, "Large", "Small")',
  function: "DIVIDE(part, whole)",
};
const TYPES: Record<string, string> = { number: "a number", text: "text", date: "a date", yes: "yes or no", any: "a value" };

/** Writes a measure, calculated column or function, with help on the way. */
export function FormulaDialog({ start, onClose, onSaved }: { start: Making; onClose: () => void; onSaved: () => void }) {
  const { path, model, fields } = useReporting();
  const frame = useRef<HTMLDialogElement>(null);
  const first = useRef<HTMLInputElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const saved = "id" in start && !start.ready ? start : null;
  const ready = "id" in start && start.ready;
  const from = "id" in start ? start : null;
  const { kind } = start;
  const [name, setName] = useState(from?.name ?? "");
  const [table, setTable] = useState(from?.table || start.table || (kind === "function" ? "" : model.tables.find((one) => !one.lookup)?.name ?? ""));
  const [formula, setFormula] = useState(from?.formula ?? "");
  const [format, setFormat] = useState(from?.format ?? "");
  const [about, setAbout] = useState(from?.about ?? "");
  const [inputs, setInputs] = useState<FunctionInput[]>(from?.inputs ?? (kind === "function" ? [{ name: "part", how: "value" }, { name: "whole", how: "value" }] : []));
  const own = `In ${name.trim() || "Draft"}: `;
  const [sample, setSample] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [broken, setBroken] = useState<string[]>([]);
  const [asks, setAsks] = useState(false);
  const canWrite = model.can.write && !ready;
  const id = useId();
  const draft = { id: saved ? Number(saved.id.slice(1)) : null, kind, table, name: name.trim() || "Draft", formula, format, about, inputs, sample };
  const { data: checked, error, busy: checking } = useAsk<Checked>("check", formula.trim() ? draft : null, 350);
  const { data: uses } = useLoaded<{ fields: string[]; reports: string[] }>(`${path}/fields/${saved ? saved.id.slice(1) : 0}`);

  useEffect(() => {
    if (!frame.current?.open) frame.current?.showModal();
    (first.current?.disabled === false && !first.current.value ? first.current : editor.current)?.focus();
  }, []);

  function insert(text: string, back = 0) {
    const area = editor.current;
    const [a, b] = area ? [area.selectionStart, area.selectionEnd] : [formula.length, formula.length];
    setFormula(formula.slice(0, a) + text + formula.slice(b));
    requestAnimationFrame(() => {
      area?.focus();
      area?.setSelectionRange(a + text.length - back, a + text.length - back);
    });
  }

  async function save() {
    setBusy(true);
    setProblem("");
    try {
      const { sample: _, id: number, ...body } = draft;
      const answer = await post<{ broken: string[] }>(`${path}/fields${number ? `/${number}` : ""}`, { ...body, name, version: saved?.version ?? 0 });
      onSaved();
      if (answer.broken.length) setBroken(answer.broken);
      else frame.current?.close();
    } catch (failure) {
      setProblem(explain(failure));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setProblem("");
    try {
      await post(`${path}/fields/${saved!.id.slice(1)}/delete`, { version: saved!.version });
      onSaved();
      frame.current?.close();
    } catch (failure) {
      setAsks(false);
      setProblem(explain(failure));
    } finally {
      setBusy(false);
    }
  }

  const where = uses ? [...uses.fields.map((one) => `“${one}”`), ...uses.reports.map((one) => `the report “${one}”`)] : [];
  return (
    <dialog ref={frame} className="plan-dialog formula-dialog" aria-labelledby={`${id}title`} onClose={onClose}>
      <div className="formula-top">
        <div>
          <h2 id={`${id}title`}>{ready ? from!.name : saved ? `Change ${saved.name}` : `New ${TITLES[kind]}`}</h2>
          <p className="hint">{ready ? "This comes with the tool, so it can't change. Copy the formula to make your own." : SAY[kind]}</p>
        </div>
        <button type="button" className="visual-tool" title="Close" onClick={() => frame.current?.close()}><X size={18} aria-hidden /><span className="visually-hidden">Close</span></button>
      </div>
      <div className="formula-body">
        <div className="formula-main">
          <div className="formula-names">
            {!ready && (
              <div className="form-row"><label htmlFor={`${id}name`}>Name</label>
                <input ref={first} id={`${id}name`} className="input" maxLength={60} autoComplete="off" disabled={!canWrite} placeholder={kind === "function" ? "ShareOf" : kind === "column" ? "Size" : "Profit margin"} value={name} onChange={(event) => setName(event.target.value)} />
              </div>
            )}
            {kind !== "function" && (
              <div className="form-row"><label htmlFor={`${id}table`}>{kind === "column" ? "Column of" : "Listed under"}</label>
                <select id={`${id}table`} className="input" disabled={!canWrite || (kind === "column" && !!saved)} value={table} onChange={(event) => setTable(event.target.value)}>
                  {model.tables.map((one) => <option key={one.name}>{one.name}</option>)}
                </select>
              </div>
            )}
            {kind !== "function" && (
              <div className="form-row"><label htmlFor={`${id}format`}>Show as</label>
                <select id={`${id}format`} className="input" disabled={!canWrite} value={format} onChange={(event) => setFormat(event.target.value)}>
                  {Object.entries(model.formats).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
                </select>
              </div>
            )}
          </div>
          {kind === "function" && <Inputs inputs={inputs} disabled={!canWrite} onChange={setInputs} />}
          <div className="form-row">
            <label htmlFor={`${id}formula`}>Formula</label>
            <Editor id={`${id}formula`} area={editor} value={formula} onChange={setFormula} disabled={!canWrite && !ready} readOnly={ready || !canWrite} inputs={inputs.map((one) => one.name)} home={kind === "column" ? table : ""}
              wrong={checked && !checked.in_sample ? checked.at : null} placeholder={`For example: ${EXAMPLES[kind]}`} />
          </div>
          {kind === "function" && !ready && (
            <div className="form-row"><label htmlFor={`${id}sample`}>Try it</label>
              <input id={`${id}sample`} className="input code" autoComplete="off" spellCheck={false} placeholder={`${name || "MyFunction"}(${inputs.map(() => "…").join(", ")})`} value={sample} onChange={(event) => setSample(event.target.value)} />
            </div>
          )}
          <Outcome kind={kind} checked={checked?.error.startsWith(own) ? { ...checked, error: checked.error.slice(own.length) } : checked} error={error} busy={checking} empty={!formula.trim()} hasSample={!!sample.trim()} />
          {!ready && (
            <div className="form-row"><label htmlFor={`${id}about`}>What it says <span className="hint">(others see this)</span></label>
              <input id={`${id}about`} className="input" maxLength={300} autoComplete="off" disabled={!canWrite} value={about} onChange={(event) => setAbout(event.target.value)} />
            </div>
          )}
          {saved && where.length > 0 && <p className="hint">Used by {where.slice(0, 5).join(", ")}{where.length > 5 ? ` and ${where.length - 5} more` : ""}. A new name is put in their formulas for you.</p>}
        </div>
        <Help onInsert={insert} fields={[...fields.values()].filter((field) => !field.error).map((field) => ({ text: field.is === "measure" ? `[${field.name}]` : `${quoted(field.table)}[${field.name}]`, about: field.about, table: field.table }))} />
      </div>
      {broken.length > 0 && <p className="error" role="alert">Saved. These don't work anymore because of it: {broken.join(", ")}.</p>}
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className="dialog-actions">
        {saved && canWrite && (asks
          ? <span className="ask-delete">Delete it for everyone? <button type="button" className="button button-quiet" disabled={busy} onClick={() => void remove()}>Yes, delete</button></span>
          : <button type="button" className="button button-quiet with-icon push" onClick={() => setAsks(true)}><Trash2 size={16} aria-hidden />Delete</button>)}
        <button type="button" className="button button-quiet" onClick={() => frame.current?.close()}>{canWrite && !broken.length ? "Cancel" : "Close"}</button>
        {canWrite && !broken.length && <button type="button" className="button" disabled={busy || !name.trim() || !checked?.fits || checking} onClick={() => void save()}>Save</button>}
      </div>
    </dialog>
  );
}

export function quoted(table: string): string {
  return /^[A-Za-z]\w*$/.test(table) && table !== "Date" ? table : `'${table}'`;
}

function Outcome({ kind, checked, error, busy, empty, hasSample }: { kind: Custom["kind"]; checked?: Checked; error: string; busy: boolean; empty: boolean; hasSample: boolean }) {
  let body: ReactNode = null;
  if (error) body = <><TriangleAlert size={16} aria-hidden />{error}</>;
  else if (empty) body = <span className="hint">The result shows here while you type.</span>;
  else if (!checked) body = <span className="hint">Checking…</span>;
  else if (checked.error) body = <><TriangleAlert size={16} aria-hidden />{checked.in_sample ? `Try it: ${checked.error}` : checked.error}</>;
  else if (kind === "function") body = <><Check size={16} aria-hidden />{hasSample ? <>That gives <b>{checked.value === null ? "nothing" : exact(checked.value, checked.shown)}</b></> : "This reads well. Try it above to see what comes out."}</>;
  else if (kind === "column") body = <><Check size={16} aria-hidden /><span>Gives {TYPES[checked.type]}, such as <b>{checked.rows.map((one) => (one === null ? "nothing" : exact(one, checked.shown))).join(", ") || "nothing yet"}</b></span></>;
  else body = <><Check size={16} aria-hidden /><span>Without any filter it is <b>{checked.value === null ? "blank" : exact(checked.value, checked.shown)}</b></span></>;
  const wrong = !!error || !!checked?.error;
  return <p className={`outcome ${wrong && !empty ? "outcome-wrong" : ""} ${busy ? "visual-old" : ""}`} role="status">{body}</p>;
}

function Inputs({ inputs, disabled, onChange }: { inputs: FunctionInput[]; disabled: boolean; onChange: (inputs: FunctionInput[]) => void }) {
  const set = (at: number, more: Partial<FunctionInput>) => onChange(inputs.map((one, place) => (place === at ? { ...one, ...more } : one)));
  return (
    <fieldset className="inputs" disabled={disabled}>
      <legend>Inputs</legend>
      {inputs.map((input, at) => (
        <div key={at}>
          <input className="input code" aria-label={`Name of input ${at + 1}`} maxLength={40} value={input.name} onChange={(event) => set(at, { name: event.target.value })} />
          <select className="input" aria-label={`What ${input.name || "the input"} is`} value={input.how} onChange={(event) => set(at, { how: event.target.value as FunctionInput["how"] })}>
            <option value="value">A value, worked out once</option>
            <option value="expression">A formula, field or table</option>
          </select>
          <button type="button" className="visual-tool" onClick={() => onChange(inputs.filter((_, place) => place !== at))}><X size={16} aria-hidden /><span className="visually-hidden">Remove {input.name}</span></button>
        </div>
      ))}
      {inputs.length < 8 && !disabled && <button type="button" className="chip-button" onClick={() => onChange([...inputs, { name: `input${inputs.length + 1}`, how: "value" }])}>Add an input</button>}
      <p className="hint">Pick “A formula” when the function changes filters, such as CALCULATE(input, …), or needs a field or table.</p>
    </fieldset>
  );
}

const PIECE = /(\/\/[^\n]*|--[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|("(?:[^"]|"")*"?)|('(?:[^']|'')+'?)|(\[[^\]\n]*\]?)|(\d+(?:\.\d+)?)|([A-Za-z_][\w.]*)|(\s+)|([\s\S])/g;
const WORDS = new Set(["VAR", "RETURN", "IN", "NOT", "TRUE", "FALSE"]);

interface Suggestion {
  text: string;
  shows: string;
  about: string;
  /** How far the cursor goes back after it. */
  back: number;
}

/** A place to write formulas, with colors, and names to choose from while typing. */
function Editor({ id, area, value, onChange, disabled, readOnly, inputs, home, wrong, placeholder }: {
  id: string; area: React.RefObject<HTMLTextAreaElement | null>; value: string; onChange: (text: string) => void; disabled: boolean; readOnly: boolean; inputs: string[]; home: string; wrong: [number, number] | null; placeholder: string;
}) {
  const { model, fields } = useReporting();
  const [caret, setCaret] = useState(0);
  const [asked, setAsked] = useState(false);
  const [at, setAt] = useState(0);
  const mark = useRef<HTMLSpanElement>(null);
  const back = useRef<HTMLPreElement>(null);
  const [spot, setSpot] = useState({ left: 0, top: 0 });

  const names = useMemo(() => new Set(model.functions.map((one) => one.name)), [model]);
  const found = useMemo(() => {
    if (!asked || readOnly) return { start: caret, list: [] as Suggestion[] };
    const before = value.slice(0, caret);
    // Nothing to suggest inside a text or a comment.
    if (((before.match(/"/g) ?? []).length) % 2 || /(?:\/\/|--)[^\n]*$/.test(before)) return { start: caret, list: [] };
    const bracket = /(?:'((?:[^']|'')*)'|([A-Za-z_]\w*))?\[([^\]\n]*)$/.exec(before);
    if (bracket) {
      const typed = bracket[3]!.toLowerCase();
      const table = (bracket[1] ?? bracket[2] ?? "").toLowerCase();
      const start = caret - bracket[3]!.length;
      const known = [...fields.values()].filter((field) => !field.error && (table ? field.is !== "measure" && field.table.toLowerCase() === table : field.is === "measure" || field.table === home));
      return { start, list: known.filter((field) => field.name.toLowerCase().includes(typed)).map((field) => ({ text: `${field.name}]`, shows: field.name, about: field.about || field.table, back: 0 })) };
    }
    const word = /('?)([A-Za-z_][\w.]*)$/.exec(before);
    if (!word) return { start: caret, list: [] };
    const typed = word[2]!.toLowerCase();
    const start = caret - word[0].length;
    const list: (Suggestion & { rank: number })[] = [];
    const add = (name: string, one: Suggestion) => {
      const place = name.toLowerCase().indexOf(typed);
      if (place >= 0) list.push({ ...one, rank: place === 0 ? 0 : 1 });
    };
    for (const table of model.tables) add(table.name, { text: `${quoted(table.name)}[`, shows: table.name, about: table.about, back: 0 });
    if (!word[1]) {
      for (const input of inputs) add(input, { text: input, shows: input, about: "Input", back: 0 });
      for (const one of model.custom) if (one.kind === "function") add(one.name, { text: `${one.name}()`, shows: `${one.name}(${one.inputs.map((input) => input.name).join(", ")})`, about: one.about, back: 1 });
      for (const one of model.functions) add(one.name, { text: `${one.name}()`, shows: one.shape, about: one.about, back: one.shape.endsWith("()") ? 0 : 1 });
      for (const field of fields.values()) if (field.is === "measure" && !field.error) add(field.name, { text: `[${field.name}]`, shows: `[${field.name}]`, about: field.about, back: 0 });
    }
    return { start, list: list.sort((a, b) => a.rank - b.rank || a.shows.length - b.shows.length) };
  }, [asked, readOnly, caret, value, fields, model, inputs, home]);
  const list = found.list.slice(0, 40);
  const here = Math.min(at, Math.max(list.length - 1, 0));

  useEffect(() => {
    if (list.length && mark.current) setSpot({ left: Math.min(mark.current.offsetLeft, (back.current?.clientWidth ?? 600) - 330), top: mark.current.offsetTop + 24 - (area.current?.scrollTop ?? 0) });
  }, [list.length, value, caret, area]);

  function take(one: Suggestion) {
    const after = value.slice(caret);
    // Typing goes on after a bracket that is there already.
    const text = one.text.endsWith("]") && after.startsWith("]") ? one.text.slice(0, -1) : one.text.endsWith("()") && after.startsWith("(") ? one.text.slice(0, -2) : one.text;
    const next = value.slice(0, found.start) + text + after;
    const place = found.start + text.length - (text === one.text ? one.back : 0) + (text.length < one.text.length ? 1 : 0);
    onChange(next);
    setAsked(one.text.endsWith("["));
    setAt(0);
    setCaret(place);
    requestAnimationFrame(() => {
      area.current?.focus();
      area.current?.setSelectionRange(place, place);
    });
  }

  function key(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (!list.length) return;
    if (event.key === "ArrowDown") setAt((here + 1) % list.length);
    else if (event.key === "ArrowUp") setAt((here + list.length - 1) % list.length);
    else if (event.key === "Enter" || event.key === "Tab") take(list[here]!);
    else if (event.key === "Escape") setAsked(false);
    else return;
    event.preventDefault();
    event.stopPropagation();
  }

  const pieces: ReactNode[] = [];
  let place = 0;
  for (const match of value.matchAll(PIECE)) {
    const [text, comment, string, table, bracket, number, word] = match;
    const kind = comment ? "comment" : string ? "string" : table ? "table" : bracket ? "bracket" : number ? "number" : word ? (WORDS.has(word.toUpperCase()) ? "word" : names.has(word.toUpperCase()) ? "function" : "name") : "";
    const bad = wrong && place < Math.max(wrong[1], wrong[0] + 1) && place + text.length > wrong[0] && text.trim() ? " bad" : "";
    if (place <= caret && caret < place + text.length) {
      const cut = caret - place;
      pieces.push(<span key={place} className={kind + bad}>{text.slice(0, cut)}<span ref={mark} />{text.slice(cut)}</span>);
    } else pieces.push(<span key={place} className={kind + bad}>{text}</span>);
    place += text.length;
  }
  if (caret >= place) pieces.push(<span key="end" ref={mark} />);

  return (
    <div className="editor">
      <pre ref={back} aria-hidden="true">{pieces}{"\n"}</pre>
      <textarea ref={area} id={id} className="code" spellCheck={false} autoCapitalize="off" autoCorrect="off" rows={8} maxLength={6000} placeholder={placeholder} value={value} disabled={disabled} readOnly={readOnly}
        role="combobox" aria-expanded={list.length > 0} aria-controls={`${id}list`} aria-autocomplete="list" aria-activedescendant={list.length ? `${id}${here}` : undefined} aria-invalid={!!wrong || undefined}
        onChange={(event) => { onChange(event.target.value); setCaret(event.target.selectionStart); setAsked(true); setAt(0); }}
        onSelect={(event) => { const next = event.currentTarget.selectionStart; if (next !== caret) { setCaret(next); if (Math.abs(next - caret) > 1) setAsked(false); } }}
        onScroll={(event) => { if (back.current) back.current.scrollTop = event.currentTarget.scrollTop; }} onBlur={() => setAsked(false)} onKeyDown={key} />
      {list.length > 0 && (
        <ul className="suggestions" id={`${id}list`} role="listbox" aria-label="Names" style={spot}>
          {list.map((one, number) => (
            <li key={`${one.shows}${number}`} id={`${id}${number}`} role="option" aria-selected={number === here} ref={number === here ? (element) => element?.scrollIntoView({ block: "nearest" }) : undefined}
              onPointerDown={(event) => { event.preventDefault(); take(one); }}>
              <b>{one.shows}</b>
              <small>{one.about}</small>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Fields and functions to look up and put in the formula. */
function Help({ fields, onInsert }: { fields: { text: string; about: string; table: string }[]; onInsert: (text: string, back?: number) => void }) {
  const { model } = useReporting();
  const [search, setSearch] = useState("");
  const [shows, setShows] = useState<"functions" | "fields">("functions");
  const wanted = search.trim().toLowerCase();
  const functions = [
    ...model.custom.filter((one) => one.kind === "function").map((one) => ({ name: one.name, shape: `${one.name}(${one.inputs.map((input) => input.name).join(", ")})`, about: one.about, group: "Yours and ready-made" })),
    ...model.functions,
  ].filter((one) => !wanted || `${one.name} ${one.about}`.toLowerCase().includes(wanted));
  const groups = [...new Set(functions.map((one) => one.group))];
  const shown = fields.filter((one) => !wanted || one.text.toLowerCase().includes(wanted));
  const tables = [...new Set(shown.map((one) => one.table))];
  return (
    <aside className="formula-help" aria-label="Functions and fields">
      <div className="switcher" role="group" aria-label="What to look up">
        <button type="button" aria-pressed={shows === "functions"} onClick={() => setShows("functions")}>Functions</button>
        <button type="button" aria-pressed={shows === "fields"} onClick={() => setShows("fields")}>Fields</button>
      </div>
      <div className="search"><Search size={15} aria-hidden /><input type="search" aria-label="Search" placeholder={shows === "functions" ? "Such as last year" : "Search fields"} value={search} onChange={(event) => setSearch(event.target.value)} /></div>
      <div className="pane-scroll">
        {shows === "functions" && groups.map((group) => (
          <details key={group} open={!!wanted || undefined}>
            <summary>{group}</summary>
            <ul>
              {functions.filter((one) => one.group === group).map((one) => (
                <li key={one.name}><button type="button" onClick={() => onInsert(`${one.name}()`, one.shape.endsWith("()") ? 0 : 1)}><b>{one.shape}</b><small>{one.about}</small></button></li>
              ))}
            </ul>
          </details>
        ))}
        {shows === "fields" && tables.map((table) => (
          <details key={table} open={!!wanted || undefined}>
            <summary>{table}</summary>
            <ul>
              {shown.filter((one) => one.table === table).map((one) => <li key={one.text}><button type="button" onClick={() => onInsert(one.text)}><b>{one.text}</b>{one.about && <small>{one.about}</small>}</button></li>)}
            </ul>
          </details>
        ))}
      </div>
    </aside>
  );
}
