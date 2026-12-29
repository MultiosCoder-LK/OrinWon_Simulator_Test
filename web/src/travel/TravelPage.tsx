import { useCallback, useMemo, useState } from "react";
import { Link } from "react-router";
import { explain, type PageCard, type Section } from "../api";
import { useView } from "../ledger/context";
import "../ledger/ledger.css";
import "../payroll/payroll.css";
import { Tab, useRights } from "../rights";
import { useLoaded } from "../useLoaded";
import { ApprovalsView } from "./ApprovalsView";
import { Go, placeOf, TravelContext, useTravel, type Travel } from "./context";
import { FormsView } from "./FormsView";
import { FormView } from "./FormView";
import { HomeView } from "./HomeView";
import { SetupView } from "./SetupView";
import "./travel.css";
import type { Basics } from "./types";

const MENU: Record<string, string> = {
  home: "Home",
  reports: "Expenses",
  trips: "Trips",
  approvals: "Approvals",
  setup: "Setup",
};

/** Trips and expense reports. Everyone has their own, and the server decides what else they see. */
export function TravelPage({ section, page, path }: { section: Section; page: PageCard; path: string }) {
  const [revision, setRevision] = useState(0);
  const { data: basics, error } = useLoaded<Basics>(`${path}/basics`, revision);
  const reload = useCallback(() => setRevision((before) => before + 1), []);
  const travel = useMemo<Travel | null>(() => (basics ? { path, basics, revision, reload } : null), [path, basics, revision, reload]);

  if (!travel) return error ? <p>{explain(error)}</p> : null;
  return (
    <TravelContext value={travel}>
      <div className="plan ledger travel">
        <header className="ledger-head">
          <p className="crumb">
            <Link to={`/${section.slug}`}>{section.name}</Link>
          </p>
          <h1>{page.name}</h1>
          <span className="company">{travel.basics.company}</span>
        </header>
        <MenuBar />
        <View />
      </div>
    </TravelContext>
  );
}

function MenuBar() {
  const { may } = useRights();
  const view = useView();
  const name = view.get("view") || "home";
  const here = name === "form" ? "" : name;
  return (
    <nav className="ledger-bar" aria-label="Travel & Expense">
      <div className="ledger-menus">
        {Object.entries(MENU)
          .filter(([key]) => key !== "setup" || may("read", placeOf("setup")))
          .map(([key, label]) => (
            <Go key={key} view={key} className={key === here ? "here" : undefined}>
              {label}
            </Go>
          ))}
      </div>
    </nav>
  );
}

function View() {
  const { basics } = useTravel();
  const view = useView();
  const id = view.get("id");
  const name = view.get("view") || "home";
  if (name === "setup") {
    return (
      <Tab places={[placeOf("setup")]}>
        <SetupView />
      </Tab>
    );
  }
  switch (name) {
    case "form":
      return <FormView key={id} id={id} />;
    case "reports":
      return <FormsView key="report" kind="report" />;
    case "trips":
      return <FormsView key="trip" kind="trip" />;
    case "approvals":
      return <ApprovalsView />;
    default:
      return (
        <>
          {!basics.me && (
            <p className="scenario-bar">
              Your login isn't connected to an employee yet, so you have no trips or expenses of your own. An admin can connect it in
              Timekeeping, under Employees.
            </p>
          )}
          <HomeView />
        </>
      );
  }
}
