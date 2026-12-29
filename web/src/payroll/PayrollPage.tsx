import { useCallback, useMemo, useState } from "react";
import { Link } from "react-router";
import { explain, type PageCard, type Section } from "../api";
import { useView } from "../ledger/context";
import "../ledger/ledger.css";
import { Tab, useRights } from "../rights";
import { useLoaded } from "../useLoaded";
import { AccountsView } from "./AccountsView";
import { CalendarsView, CalendarView } from "./CalendarsView";
import { CardView } from "./CardView";
import { CorrectionsView } from "./Corrections";
import { EmployeesView, EmployeeView } from "./EmployeesView";
import { LaborView } from "./LaborView";
import { LeavePersonView, LeaveView } from "./LeaveView";
import { MyPay, MyTime } from "./MineView";
import { OwedView } from "./OwedView";
import "./payroll.css";
import { PayTypesView } from "./PayTypesView";
import { PlansView } from "./PlansView";
import { QuartersView } from "./QuartersView";
import { ReportsView } from "./ReportsView";
import { ReturnView } from "./ReturnView";
import { RunsView } from "./RunsView";
import { RunView } from "./RunView";
import { SettingsView } from "./SettingsView";
import { StatementView } from "./StatementView";
import { TaxesView } from "./TaxesView";
import { TimeView } from "./TimeView";
import { MyW2, W2sView, W2View } from "./W2sView";
import { Go, PayContext, placeOf, usePay, type Pay } from "./context";
import type { Basics, Tool as AnyTool } from "./types";

type Tool = Exclude<AnyTool, "people">;

interface Props {
  tool: Tool;
  section: Section;
  page: PageCard;
  path: string;
}

const MENUS: Record<Tool, Record<string, string>> = {
  time: { home: "Timecards", types: "Pay types", leave: "Leave", corrections: "Corrections", employees: "Employees", labor: "Labor accounts", periods: "Pay periods", settings: "Setup" },
  payroll: {
    home: "Pay runs",
    employees: "Employees",
    types: "Pay types",
    plans: "Benefits",
    taxes: "Taxes",
    owed: "To pay",
    quarters: "Quarterly taxes",
    w2s: "W-2s",
    reports: "Reports",
    accounts: "Ledger accounts",
    periods: "Pay periods",
    settings: "Setup",
  },
};
/** The menu item that a view without one belongs to. */
const WITHIN: Record<string, string> = { card: "home", "leave-person": "leave", run: "home", statement: "home", employee: "employees", return: "quarters", w2: "w2s", period: "periods" };

/** Timekeeping and payroll. They share employees and setup, so both are drawn here. */
export function PayrollPage({ tool, section, page, path }: Props) {
  const [revision, setRevision] = useState(0);
  const { data: basics, error } = useLoaded<Basics>(`${path}/basics`, revision);
  const reload = useCallback(() => setRevision((before) => before + 1), []);
  const pay = useMemo<Pay | null>(
    () => (basics ? { tool, path, basics, revision, reload } : null),
    [tool, path, basics, revision, reload],
  );

  if (!pay) return error ? <p>{explain(error)}</p> : null;
  return (
    <PayContext value={pay}>
      <div className="plan ledger payroll">
        <header className="ledger-head">
          <p className="crumb">
            <Link to={`/${section.slug}`}>{section.name}</Link>
          </p>
          <h1>{page.name}</h1>
          <span className="company">{pay.basics.company}</span>
        </header>
        {pay.basics.sees_everyone && <MenuBar />}
        <View />
      </div>
    </PayContext>
  );
}

function MenuBar() {
  const { may } = useRights();
  const tool = usePay().tool as Tool;
  const view = useView().get("view") || "home";
  const place = WITHIN[view] ?? view;
  return (
    <nav className="ledger-bar" aria-label={tool === "time" ? "Timekeeping" : "Payroll"}>
      <div className="ledger-menus">
        {Object.entries(MENUS[tool]).filter(([key]) => may("read", placeOf(tool, key))).map(([key, name]) => (
          <Go key={key} view={key} className={key === place ? "here" : undefined}>
            {name}
          </Go>
        ))}
      </div>
    </nav>
  );
}

/** With access to only some tabs, the first of them takes the place of a home that isn't among them. */
function View() {
  const { tool, basics } = usePay();
  const { may } = useRights();
  const view = useView();
  const name = view.get("view");
  if (!basics.sees_everyone || name === "statement") return <Inside name={name} />;
  const readable = Object.keys(MENUS[tool as Tool]).find((key) => may("read", placeOf(tool, key)));
  const shown = name || (may("read", placeOf(tool, "home")) ? "home" : readable ?? "home");
  return (
    <Tab places={[placeOf(tool, shown)]}>
      <Inside name={shown} />
    </Tab>
  );
}

function Inside({ name }: { name: string }) {
  const { tool, basics } = usePay();
  const view = useView();
  const id = view.get("id");
  if (name === "statement") return <StatementView id={id} />;
  if (!basics.sees_everyone) {
    if (basics.me && name === "w2") return <MyW2 key={view.get("year")} year={view.get("year")} />;
    if (basics.me) return tool === "time" ? <MyTime /> : <MyPay />;
    return (
      <p className="empty">
        This shows your own {tool === "time" ? "timecard" : "pay statements and W-2s"} once an admin has connected your login to you as an
        employee.
      </p>
    );
  }
  switch (name) {
    case "card":
      return <CardView key={id} id={id} />;
    case "run":
      return <RunView key={id} id={id} />;
    case "employees":
      return <EmployeesView />;
    case "employee":
      return <EmployeeView key={id} id={id} />;
    case "leave":
      return <LeaveView />;
    case "leave-person":
      return <LeavePersonView key={id} id={id} />;
    case "types":
      return <PayTypesView />;
    case "labor":
      return <LaborView />;
    case "plans":
      return <PlansView />;
    case "taxes":
      return <TaxesView />;
    case "owed":
      return <OwedView />;
    case "corrections":
      return <CorrectionsView />;
    case "quarters":
      return <QuartersView />;
    case "return":
      return <ReturnView key={`${view.get("year")}/${view.get("quarter")}/${id}`} />;
    case "w2s":
      return <W2sView key={view.get("year")} />;
    case "w2":
      return <W2View key={`${view.get("year")}/${id}`} id={id} year={view.get("year")} />;
    case "reports":
      return <ReportsView />;
    case "accounts":
      return <AccountsView />;
    case "periods":
      return <CalendarsView />;
    case "period":
      return <CalendarView key={id} id={id} />;
    case "settings":
      return <SettingsView />;
    default:
      return tool === "time" ? <TimeView /> : <RunsView />;
  }
}
