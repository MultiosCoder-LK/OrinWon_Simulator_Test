import { ArrowLeft, ChevronDown, Copy, Pencil, Plus, Printer, Redo2, RefreshCw, Save, Share2, Trash2, Undo2, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { Menu } from "../ledger/Parts";
import { to, useView } from "../ledger/context";
import { useLoaded } from "../useLoaded";
import { useTitle } from "../useTitle";
import { Canvas, COLUMNS, freePlace, settle } from "./Canvas";
import type { Pick } from "./Charts";
import { DataPane } from "./DataPane";
import { SHAPES, isValue, useReporting, valueOf } from "./model";
import { ICONS, SetupPane, withField } from "./SetupPane";
import type { Definition, Field, Filter, Page, Report, Visual, VisualKind } from "./types";
import { VisualView } from "./VisualView";

const id = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
const emptyPage = (name: string): Page => ({ id: id(), name, filters: [], visuals: [] });
const EMPTY: Report = {
  id: "new", name: "", summary: "", shared: false, version: 0, definition: { filters: [], pages: [emptyPage("Page 1")] }, ready: false, can_change: true, mine: true, owner: "", hidden: false,
};
/** How wide the page is on paper, turned sideways. */
const PAPER = 1000;

/** Opens a report, or a new one. */
export function ReportView({ name }: { name: string }) {
  const { path } = useReporting();
  if (name === "new") return <Open key="new" report={EMPTY} />;
  return <Load key={name} address={`${path}/reports/${name}`} />;
}

function Load({ address }: { address: string }) {
  const { data, error } = useLoaded<Report>(address);
  if (error) return <p className="empty">{explain(error)}</p>;
  return data ? <Open report={{ ...data, id: String(data.id) }} /> : null;
}

interface Steps {
  past: Definition[];
  now: Definition;
  future: Definition[];
  /** What the last change was about. Several of the same after each other are one step to undo. */
  step: string;
  at: number;
}

function Open({ report }: { report: Report }) {
  const { path, model, fields, reload } = useReporting();
  const view = useView();
  const navigate = useNavigate();
  const [details, setDetails] = useState(report);
  const [steps, setSteps] = useState<Steps>({ past: [], now: report.definition, future: [], step: "", at: 0 });
  const [saved, setSaved] = useState(report.definition);
  const [chosen, setChosen] = useState<string | null>(null);
  const [pick, setPick] = useState<{ visual: string; pick: Pick; filters: Filter[] } | null>(null);
  const [slices, setSlices] = useState<Record<string, Filter[]>>({});
  const [sorts, setSorts] = useState<Record<string, Visual["sort"]>>({});
  const [dialog, setDialog] = useState<"save" | "copy" | "delete" | null>(null);
  const [problem, setProblem] = useState("");
  const [printing, setPrinting] = useState(false);
  useTitle(details.name || "New report");

  const isNew = details.id === "new";
  const canBuild = model.can.build;
  const editing = canBuild && (isNew || (view.get("edit") === "1" && details.can_change));
  const definition = steps.now;
  const page = definition.pages.find((one) => one.id === view.get("page")) ?? definition.pages[0]!;
  const visual = editing ? (page.visuals.find((one) => one.id === chosen) ?? null) : null;
  const dirty = editing && definition !== saved;

  const change = useCallback((next: Definition, step = "") => {
    setSteps((before) => {
      const same = step !== "" && step === before.step && Date.now() - before.at < 1500;
      return { past: same ? before.past : [...before.past.slice(-60), before.now], now: next, future: [], step, at: Date.now() };
    });
  }, []);
  const undo = () => setSteps((before) => (before.past.length ? { past: before.past.slice(0, -1), now: before.past.at(-1)!, future: [before.now, ...before.future], step: "", at: 0 } : before));
  const redo = () => setSteps((before) => (before.future.length ? { past: [...before.past, before.now], now: before.future[0]!, future: before.future.slice(1), step: "", at: 0 } : before));

  const changePage = useCallback((next: Page, step = "") => change({ ...definition, pages: definition.pages.map((one) => (one.id === next.id ? next : one)) }, step && `${step}${next.id}`), [change, definition]);
  const changeVisual = useCallback((next: Visual, step = "") => changePage({ ...page, visuals: page.visuals.map((one) => (one.id === next.id ? next : one)) }, step && `${step}${next.id}`), [changePage, page]);
  const onPlace = useCallback((next: Visual, step = "") => changePage({ ...page, visuals: settle(page.visuals, next) }, step && `${step}${next.id}`), [changePage, page]);

  function goTo(next: Page) {
    setChosen(null);
    setPick(null);
    view.set({ page: next.id });
  }

  function add(kind: VisualKind, field?: Field, at?: { x: number; y: number }) {
    const [w, h] = SHAPES[kind].size;
    const spot = at ? { x: Math.min(at.x, COLUMNS - w), y: at.y } : freePlace(page.visuals, w, h);
    let next: Visual = { id: id(), kind, title: "", ...spot, w, h, groups: [], series: null, values: [], filters: [], picked: [], sort: null, limit: null, text: "", options: {} };
    if (field) next = kind === "card" ? { ...next, values: [valueOf(field)] } : withField(next, field, model);
    changePage({ ...page, visuals: at ? settle([...page.visuals, next], next) : [...page.visuals, next] });
    setChosen(next.id);
  }

  function addField(field: Field, on: Visual | null = visual, at?: { x: number; y: number }) {
    if (on && on.kind !== "text") {
      changeVisual(withField(on, field, model));
      setChosen(on.id);
    } else add(isValue(field, model) ? "card" : "table", field, at);
  }

  function remove(gone: string) {
    changePage({ ...page, visuals: page.visuals.filter((one) => one.id !== gone) });
    if (chosen === gone) setChosen(null);
  }

  // Leaving with something unsaved asks first, also through the links around the tool.
  const unsaved = useRef(false);
  unsaved.current = dirty;
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => unsaved.current && event.preventDefault();
    const follow = (event: MouseEvent) => {
      const link = (event.target as Element).closest?.("a[href]");
      if (!link || !unsaved.current || link.hasAttribute("download") || event.metaKey || event.ctrlKey) return;
      if (!window.confirm("This report has changes that aren't saved. Leave anyway?")) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", warn);
    document.addEventListener("click", follow, true);
    return () => {
      window.removeEventListener("beforeunload", warn);
      document.removeEventListener("click", follow, true);
    };
  }, []);

  async function store(next: { name: string; summary: string; shared: boolean }, copy: boolean) {
    const body = { ...next, version: details.version, definition };
    const kept = copy || isNew;
    const answer = await post<{ id: number; version: number }>(`${path}/reports${kept ? "" : `/${details.id}`}`, body);
    setSaved(definition);
    unsaved.current = false;
    if (kept) void navigate(to("report", { id: answer.id, edit: 1, page: page.id }), { replace: isNew });
    else setDetails({ ...details, ...next, version: answer.version });
  }

  async function save() {
    if (isNew) return setDialog("save");
    setProblem("");
    try {
      await store({ name: details.name, summary: details.summary, shared: details.shared }, false);
    } catch (failure) {
      setProblem(explain(failure));
    }
  }

  const keys = useRef({ save, undo, redo });
  keys.current = { save, undo, redo };
  useEffect(() => {
    if (!editing) return;
    const press = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || document.querySelector("dialog[open]")) return;
      const letter = event.key.toLowerCase();
      const typing = (event.target as Element).closest("input, textarea");
      if (letter === "s") {
        event.preventDefault();
        void keys.current.save();
      } else if (letter === "z" && !typing) {
        event.preventDefault();
        if (event.shiftKey) keys.current.redo();
        else keys.current.undo();
      }
    };
    document.addEventListener("keydown", press);
    return () => document.removeEventListener("keydown", press);
  }, [editing]);

  useEffect(() => {
    if (!printing) return;
    // Charts need a moment to draw themselves in the new size.
    const timer = setTimeout(() => {
      window.print();
      setPrinting(false);
    }, 700);
    return () => clearTimeout(timer);
  }, [printing]);

  const pickedOf = (one: Visual) => slices[one.id] ?? one.picked;
  const slicers = page.visuals.filter((one) => one.kind === "slicer");
  function filtersFor(one: Visual): Filter[] {
    const from = slicers.filter((slicer) => slicer.id !== one.id).flatMap(pickedOf);
    const clicked = pick && pick.visual !== one.id ? pick.filters : [];
    return [...definition.filters, ...page.filters, ...from, ...clicked];
  }
  const used = useMemo(() => new Set(visual ? [...visual.groups, ...(visual.series ? [visual.series] : []), ...visual.values.map((value) => value.field)] : []), [visual]);
  const beside = [...new Set(page.visuals.flatMap((one) => one.values.map((value) => fields.get(value.field)?.table ?? "")))].filter(Boolean).sort();
  const isFiltered = !!pick || Object.values(slices).some((one) => one.length);
  const taken = new Date(model.taken_at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  return (
    <div className={editing ? "designer" : "report-view"}>
      <header className="report-head">
        <button type="button" className="visual-tool" title="All reports" onClick={() => { if (!dirty || window.confirm("This report has changes that aren't saved. Leave anyway?")) { unsaved.current = false; view.go("home"); } }}>
          <ArrowLeft size={18} aria-hidden /><span className="visually-hidden">All reports</span>
        </button>
        <div className="report-name">
          <h2>{details.name || "New report"}</h2>
          <p className="hint">
            {details.ready ? "Comes with the tool" : isNew ? "Not saved yet" : dirty ? "Changes aren't saved yet" : details.shared ? "Shared with everyone who can open Reports" : "Only you can see it"}
            {" · "}Data as of {taken}
          </p>
        </div>
        <div className="report-actions">
          {editing ? (
            <>
              <button type="button" className="visual-tool" title="Undo" disabled={!steps.past.length} onClick={undo}><Undo2 size={18} aria-hidden /><span className="visually-hidden">Undo</span></button>
              <button type="button" className="visual-tool" title="Redo" disabled={!steps.future.length} onClick={redo}><Redo2 size={18} aria-hidden /><span className="visually-hidden">Redo</span></button>
              {!isNew && <button type="button" className="button button-quiet with-icon" onClick={() => setDialog("save")}><Share2 size={17} aria-hidden />Name and sharing</button>}
              <button type="button" className="button with-icon" disabled={!isNew && !dirty} onClick={() => void save()}><Save size={17} aria-hidden />Save</button>
              {!isNew && <button type="button" className="button button-quiet" onClick={() => { if (!dirty || window.confirm("Leave without saving your changes?")) { setSteps({ past: [], now: saved, future: [], step: "", at: 0 }); view.set({ edit: null }); } }}>Done</button>}
            </>
          ) : (
            <>
              {isFiltered && <button type="button" className="button button-quiet with-icon" onClick={() => { setPick(null); setSlices({}); }}><X size={17} aria-hidden />Clear picks</button>}
              <button type="button" className="button button-quiet with-icon" onClick={reload}><RefreshCw size={17} aria-hidden />Refresh</button>
              <button type="button" className="button button-quiet with-icon" disabled={printing} onClick={() => setPrinting(true)}><Printer size={17} aria-hidden />PDF</button>
              {canBuild && <button type="button" className="button button-quiet with-icon" onClick={() => setDialog("copy")}><Copy size={17} aria-hidden />Copy</button>}
              {canBuild && details.can_change && <button type="button" className="button with-icon" onClick={() => { setSlices({}); setPick(null); view.set({ edit: 1 }); }}><Pencil size={17} aria-hidden />Edit</button>}
            </>
          )}
        </div>
      </header>
      {problem && <p className="error" role="alert">{problem}</p>}
      {details.hidden && <p className="scenario-bar">This report has filters on data that you can't see, so some of it doesn't show for you.</p>}

      {(definition.pages.length > 1 || editing) && (
        <nav className="page-tabs" aria-label="Pages">
          {definition.pages.map((one) => (
            <button key={one.id} type="button" aria-current={one.id === page.id ? "page" : undefined} onClick={() => goTo(one)}>{one.name || "Untitled"}</button>
          ))}
          {editing && definition.pages.length < 20 && (
            <button type="button" title="New page" onClick={() => { const next = emptyPage(`Page ${definition.pages.length + 1}`); change({ ...definition, pages: [...definition.pages, next] }); goTo(next); }}>
              <Plus size={16} aria-hidden /><span className="visually-hidden">New page</span>
            </button>
          )}
          {editing && (
            <Menu className="visual-tool" label={<>Page<ChevronDown size={14} aria-hidden /></>}>
              <button type="button" onClick={() => { const next = { ...page, id: id(), name: `${page.name} (copy)`.slice(0, 80), visuals: page.visuals.map((one) => ({ ...one, id: id() })) }; change({ ...definition, pages: [...definition.pages, next] }); goTo(next); }}>Copy this page</button>
              {definition.pages[0] !== page && <button type="button" onClick={() => { const pages = [...definition.pages]; const at = pages.indexOf(page); pages.splice(at - 1, 0, ...pages.splice(at, 1)); change({ ...definition, pages }); }}>Move left</button>}
              {definition.pages.length > 1 && <button type="button" onClick={() => { change({ ...definition, pages: definition.pages.filter((one) => one !== page) }); setChosen(null); }}>Delete this page</button>}
            </Menu>
          )}
        </nav>
      )}

      {editing && (
        <div className="kind-bar" role="toolbar" aria-label="Add a visual">
          <span>Add</span>
          {(Object.keys(SHAPES) as VisualKind[]).map((kind) => {
            const Icon = ICONS[kind];
            return <button key={kind} type="button" onClick={() => add(kind)}><Icon size={17} aria-hidden />{SHAPES[kind].name}</button>;
          })}
        </div>
      )}

      <div className={editing ? "design" : "page-only"}>
        <div className="canvas-frame">
          {printing && <h1 className="print-title">{details.name}{definition.pages.length > 1 ? `: ${page.name}` : ""}</h1>}
          {!page.visuals.length && <p className="canvas-empty">{editing ? "Click a field under Data, drag one here, or add a visual above." : "This page is empty."}</p>}
          <Canvas visuals={page.visuals} editing={editing} chosen={chosen} width={printing ? PAPER : undefined} onChoose={setChosen} onPlace={onPlace} onRemove={remove}
            onDropField={(name, on, at) => { const field = fields.get(name); if (field) addField(field, on, at); }}>
            {(one) => (
              <VisualView visual={editing ? one : { ...one, sort: sorts[one.id] ?? one.sort }} filters={filtersFor(one)} pick={pick?.visual === one.id ? pick.pick : null}
                onPick={(next, filters) => setPick(next ? { visual: one.id, pick: next, filters } : null)} picked={pickedOf(one)} beside={beside}
                onSlice={(picked) => (editing ? changeVisual({ ...one, picked }, "slice") : setSlices((before) => ({ ...before, [one.id]: picked })))}
                onSort={(sort) => (editing ? changeVisual({ ...one, sort }) : setSorts((before) => ({ ...before, [one.id]: sort })))}
                more={editing ? (
                  <>
                    <button type="button" onClick={() => { const next = { ...one, id: id(), ...freePlace(page.visuals, one.w, one.h) }; changePage({ ...page, visuals: [...page.visuals, next] }); setChosen(next.id); }}><Copy size={15} aria-hidden />Copy</button>
                    <button type="button" onClick={() => remove(one.id)}><Trash2 size={15} aria-hidden />Delete</button>
                  </>
                ) : undefined} />
            )}
          </Canvas>
        </div>
        {editing && (
          <>
            <SetupPane definition={definition} page={page} visual={visual} onVisual={changeVisual} onPage={changePage} onDefinition={change} />
            <DataPane used={used} onAdd={(field) => addField(field)} />
          </>
        )}
      </div>
      {editing && !isNew && <button type="button" className="text-button delete-report" onClick={() => setDialog("delete")}>Delete this report</button>}

      {(dialog === "save" || dialog === "copy") && (
        <DetailsDialog report={details} copy={dialog === "copy"} onClose={() => setDialog(null)} onSave={(next) => store(next, dialog === "copy")} />
      )}
      {dialog === "delete" && (
        <Dialog title={`Delete “${details.name}”?`} action="Delete" onClose={() => setDialog(null)} onSubmit={async () => { await post(`${path}/reports/${details.id}/delete`); unsaved.current = false; view.go("home", {}, true); }}>
          <p>{details.shared ? "It disappears for everyone, and can't be brought back." : "It can't be brought back."}</p>
        </Dialog>
      )}
    </div>
  );
}

function DetailsDialog({ report, copy, onClose, onSave }: { report: Report; copy: boolean; onClose: () => void; onSave: (next: { name: string; summary: string; shared: boolean }) => Promise<void> }) {
  const [name, setName] = useState(copy ? `${report.name} (copy)` : report.name);
  const [summary, setSummary] = useState(report.summary);
  const [shared, setShared] = useState(copy ? false : report.shared);
  return (
    <Dialog title={copy ? "Save a copy" : "Name and sharing"} action="Save" ready={!!name.trim()} onClose={onClose} onSubmit={() => onSave({ name, summary, shared })}>
      <div className="form-row"><label htmlFor="report-name">Name</label><input id="report-name" className="input" maxLength={120} required autoFocus autoComplete="off" value={name} onChange={(event) => setName(event.target.value)} /></div>
      <div className="form-row"><label htmlFor="report-summary">What it shows</label><input id="report-summary" className="input" maxLength={300} autoComplete="off" value={summary} onChange={(event) => setSummary(event.target.value)} /></div>
      <label className="check-label"><input type="checkbox" checked={shared} onChange={(event) => setShared(event.target.checked)} /> Share it with everyone who can open Reports</label>
      <p className="hint">Everyone only gets the numbers that their user group lets them see, also in a shared report.</p>
    </Dialog>
  );
}
