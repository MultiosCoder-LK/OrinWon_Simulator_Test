import { ChartColumn, FileChartColumn, Lock, Plus, SquareFunction, TriangleAlert, Users } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { Link } from "react-router";
import { explain, type PageCard, type Section } from "../api";
import "../budget/budget.css";
import { to, useView } from "../ledger/context";
import "../ledger/ledger.css";
import { useLoaded } from "../useLoaded";
import { useTitle } from "../useTitle";
import { FormulaDialog } from "./FormulaDialog";
import { showDay } from "./format";
import { fieldsOf, ReportingContext, useReporting, type Reporting } from "./model";
import { NewFieldsView } from "./NewFieldsView";
import { ReportView } from "./ReportView";
import "./reports.css";
import type { Custom, Model } from "./types";

type Making = Custom | { kind: Custom["kind"]; table?: string };

/** Dashboards over the data of every section. The server only sends what each person may see. */
export function ReportsPage({ section, page, path }: { section: Section; page: PageCard; path: string }) {
  const [revision, setRevision] = useState(0);
  const [making, setMaking] = useState<Making | null>(null);
  const { data: model, error } = useLoaded<Model>(`${path}/model`, revision);
  const reload = useCallback(() => setRevision((before) => before + 1), []);
  const view = useView();
  const name = view.get("view") || "home";
  const reporting = useMemo<Reporting | null>(() => (model ? { path, model, fields: fieldsOf(model), revision, reload, edit: setMaking } : null), [path, model, revision, reload]);

  if (!reporting) return error ? <p>{explain(error)}</p> : null;
  const { can } = reporting.model;
  return (
    <ReportingContext value={reporting}>
      <div className="plan ledger reporting">
        {name !== "report" && (
          <>
            <header className="ledger-head">
              <p className="crumb"><Link to={`/${section.slug}`}>{section.name}</Link></p>
              <h1>{page.name}</h1>
            </header>
            <nav className="ledger-bar" aria-label="Reporting tool">
              <div className="ledger-menus">
                <Link to={to("home")} className={name === "home" ? "here" : undefined}>Reports</Link>
                {can.formulas && <Link to={to("fields")} className={name === "fields" ? "here" : undefined}>Measures, columns and functions</Link>}
                {can.admin && <Link to={to("new")} className={name === "new" ? "here" : undefined}>New fields</Link>}
              </div>
              {name === "home" && can.build && <Link className="button with-icon bar-end" to={to("report", { id: "new" })}><Plus size={18} aria-hidden />New report</Link>}
            </nav>
          </>
        )}
        {name === "report" ? <ReportView name={view.get("id") || "new"} /> : name === "fields" ? <FieldsView /> : name === "new" && can.admin ? <NewFieldsView /> : <HomeView />}
        {making && <FormulaDialog key={"id" in making ? making.id : making.kind} start={making} onClose={() => setMaking(null)} onSaved={reload} />}
      </div>
    </ReportingContext>
  );
}

interface Listed {
  reports: { id: number; name: string; summary: string; shared: boolean; mine: boolean; can_change: boolean; owner: string; updated_at: string; pages: number }[];
  ready: { id: string; name: string; summary: string; pages: number }[];
}

function HomeView() {
  const { path, revision } = useReporting();
  const { data, error } = useLoaded<Listed>(`${path}/reports`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const mine = data.reports.filter((one) => one.mine);
  const others = data.reports.filter((one) => !one.mine);
  return (
    <>
      {[["Your reports", mine] as const, ["Shared with you", others] as const].map(([title, reports]) => reports.length > 0 && (
        <section key={title}>
          <h2>{title}</h2>
          <ul className="report-list">
            {reports.map((one) => (
              <li key={one.id}>
                <Link to={to("report", { id: one.id })}>
                  <FileChartColumn size={22} aria-hidden />
                  <span><b>{one.name}</b>{one.summary && <small>{one.summary}</small>}
                    <small className="report-meta">{one.shared ? <Users size={13} aria-hidden /> : <Lock size={13} aria-hidden />}{one.shared ? "Shared" : "Only you"}{!one.mine && one.owner && `, by ${one.owner}`} · Changed {showDay(one.updated_at)}</small></span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
      <section>
        <h2>Ready-made reports</h2>
        <p className="hint">Open one to look around, and copy it to make it yours.</p>
        {data.ready.length ? (
          <ul className="report-list">
            {data.ready.map((one) => (
              <li key={one.id}>
                <Link to={to("report", { id: one.id })}><ChartColumn size={22} aria-hidden /><span><b>{one.name}</b><small>{one.summary}</small></span></Link>
              </li>
            ))}
          </ul>
        ) : <p className="empty">These need access to the data of a section, such as Accounting. An admin can give it to you.</p>}
      </section>
    </>
  );
}

const GROUPS = [["measure", "Measures", "Numbers that are worked out for whatever is on a visual."], ["column", "Calculated columns", "Values for every row of a table, to group and filter by."], ["function", "Functions", "Formulas with inputs, to use in other formulas."]] as const;

function FieldsView() {
  const { model, edit } = useReporting();
  useTitle("Measures, columns and functions");
  return (
    <>
      <p className="hint">Everyone who builds reports can use these. Formulas are written as in DAX, the language of Power BI.</p>
      {GROUPS.map(([kind, title, about]) => {
        const all = model.custom.filter((one) => one.kind === kind).sort((a, b) => Number(a.ready) - Number(b.ready) || a.name.localeCompare(b.name));
        return (
          <section key={kind} className="field-group">
            <header>
              <div><h2>{title}</h2><p className="hint">{about}</p></div>
              {model.can.write && <button type="button" className="button button-quiet with-icon" onClick={() => edit({ kind })}><Plus size={17} aria-hidden />New {kind === "column" ? "column" : kind}</button>}
            </header>
            {all.length > 0 ? (
              <ul className="field-list">
                {all.map((one) => (
                  <li key={one.id}>
                    <button type="button" onClick={() => edit(one)}>
                      {one.error ? <TriangleAlert size={16} aria-label="Doesn't work" /> : <SquareFunction size={16} aria-hidden />}
                      <span><b>{one.kind === "function" ? `${one.name}(${one.inputs.map((input) => input.name).join(", ")})` : one.name}</b><small>{one.error || one.about || one.table}</small></span>
                      <code>{one.formula.replace(/\s+/g, " ").slice(0, 90)}{one.formula.length > 90 ? "…" : ""}</code>
                      <em>{one.ready ? "Ready-made" : one.table}</em>
                    </button>
                  </li>
                ))}
              </ul>
            ) : <p className="empty">None yet.</p>}
          </section>
        );
      })}
    </>
  );
}
