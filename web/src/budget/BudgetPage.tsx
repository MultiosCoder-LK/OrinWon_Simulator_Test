import { Undo2 } from "lucide-react";
import { useCallback, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { explain, post, type PageCard, type Section } from "../api";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { ComparePanel } from "./ComparePanel";
import { Select } from "./Controls";
import { NewPlanDialog } from "./NewPlanDialog";
import { PlanPanel } from "./PlanPanel";
import { SetupPanel } from "./SetupPanel";
import type { Model, PlanInfo, Plans } from "./types";

const PANELS = { plan: "Numbers", compare: "Compare", setup: "Set up" };
type Panel = keyof typeof PANELS;

/** What every panel gets. */
export interface PanelProps {
  path: string;
  model: Model;
  year: number;
  /** Goes up after every change, so that what is on screen loads again. */
  revision: number;
  /** Sends a change to the server, then loads everything again. */
  send: <T = void>(action: string, body?: unknown) => Promise<T>;
  settings: Settings;
}

/** The choices on screen, kept in the address so that a link or a reload brings them back. */
export interface Settings {
  get: (name: string) => string | null;
  /** Null takes a choice out. */
  set: (changes: Record<string, string | number | null>) => void;
}

function useSettings(): Settings {
  const [params, setParams] = useSearchParams();
  return {
    get: (name) => params.get(name),
    set: (changes) =>
      setParams(
        (before) => {
          const after = new URLSearchParams(before);
          for (const [name, value] of Object.entries(changes)) {
            if (value === null) after.delete(name);
            else after.set(name, String(value));
          }
          return after;
        },
        { replace: true },
      ),
  };
}

interface PageProps {
  section: Section;
  page: PageCard;
  path: string;
}

/** Shows one of the plans. Each has its own accounts, formulas, versions and numbers. */
export function BudgetPage(props: PageProps) {
  const [revision, setRevision] = useState(0);
  const [isAdding, setIsAdding] = useState(false);
  const settings = useSettings();
  const { data: list, error } = useLoaded<Plans>(`${props.path}/plans`, revision);
  const reloadPlans = useCallback(() => setRevision((before) => before + 1), []);

  if (!list) return error ? <p>{explain(error)}</p> : null;
  const plan = list.plans.find((known) => String(known.id) === settings.get("plan")) ?? list.plans[0]!;
  return (
    <div className={props.page.areas.numbers === "full" ? "plan" : "plan read-only"}>
      <PlanView
        // Another plan has other versions and accounts, so everything on screen starts over.
        key={plan.id}
        {...props}
        plan={plan}
        list={list}
        settings={settings}
        reloadPlans={reloadPlans}
        onAdd={() => setIsAdding(true)}
      />
      {isAdding && (
        <NewPlanDialog
          root={props.path}
          list={list}
          onAdded={(id) => {
            reloadPlans();
            settings.set({ ...choosePlan(id), view: "plan" });
          }}
          onClose={() => setIsAdding(false)}
        />
      )}
    </div>
  );
}

/** Goes to another plan. Its versions have other ids, and other months are closed. */
function choosePlan(id: string | number | null) {
  return { plan: id, version: null, left: null, right: null, period: null };
}

interface PlanViewProps extends PageProps {
  plan: PlanInfo;
  list: Plans;
  settings: Settings;
  reloadPlans: () => void;
  onAdd: () => void;
}

function PlanView({ section, page, path: root, plan, list, settings, reloadPlans, onAdd }: PlanViewProps) {
  const path = `${root}/plans/${plan.id}`;
  const [revision, setRevision] = useState(0);
  const { data: model, error } = useLoaded<Model>(`${path}/model`, revision);
  const undo = useSubmit();

  const send = useCallback(
    async <T,>(action: string, body?: unknown): Promise<T> => {
      const answer = await post<T>(`${path}/${action}`, body);
      setRevision((before) => before + 1);
      return answer;
    },
    [path],
  );

  const chosen = settings.get("view") ?? "";
  const panel: Panel = chosen in PANELS ? (chosen as Panel) : "plan";
  const year = model?.years.find((known) => String(known.year) === settings.get("year"))?.year ?? model?.this_year ?? 0;
  const props = model && { path, model, year, revision, send, settings };

  return (
    <>
      <header className="plan-head">
        <div>
          <p className="crumb">
            <Link to={`/${section.slug}`}>{section.name}</Link>
          </p>
          <h1>{page.name}</h1>
        </div>
        <div className="plan-choice">
          <Select label="Plan" value={plan.id} onChange={(id) => settings.set(choosePlan(id))}>
            {list.plans.map((known) => (
              <option key={known.id} value={known.id}>
                {known.name}
              </option>
            ))}
          </Select>
          {list.can_set_up && (
            <button type="button" className="button button-quiet" onClick={onAdd}>
              New plan
            </button>
          )}
        </div>
        <nav className="plan-views" aria-label={page.name}>
          {(Object.keys(PANELS) as Panel[]).map((name) => (
            <button
              key={name}
              type="button"
              aria-current={name === panel ? "page" : undefined}
              onClick={() => settings.set({ view: name })}
            >
              {PANELS[name]}
            </button>
          ))}
        </nav>
        {model?.undo && (
          <button data-writes
            type="button"
            className="button button-quiet plan-undo"
            title={`Undo: ${model.undo}`}
            disabled={undo.busy}
            onClick={() => void undo.submit(() => send("undo"))}
          >
            <Undo2 size={18} aria-hidden />
            Undo
          </button>
        )}
      </header>
      <p className="error" role="alert">
        {undo.error}
      </p>
      {error && <p>{explain(error)}</p>}
      {props && panel === "plan" && <PlanPanel {...props} />}
      {props && panel === "compare" && <ComparePanel {...props} />}
      {props && panel === "setup" && (
        <SetupPanel
          {...props}
          plan={plan}
          list={list}
          onRenamed={reloadPlans}
          onDeleted={() => {
            settings.set(choosePlan(null));
            reloadPlans();
          }}
        />
      )}
    </>
  );
}
