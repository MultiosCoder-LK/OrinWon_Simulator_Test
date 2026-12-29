import { createContext, use, useCallback, useMemo, useState } from "react";
import { Link } from "react-router";
import { explain, type PageCard, type Section } from "../api";
import { useView } from "../ledger/context";
import "../ledger/ledger.css";
import { Go, PayContext, placeOf, usePay, type Pay } from "../payroll/context";
import "../payroll/payroll.css";
import type { Basics } from "../payroll/types";
import { Tab, useRights } from "../rights";
import { useLoaded } from "../useLoaded";
import { ChartView } from "./ChartView";
import { HireView } from "./HireView";
import { HomeView } from "./HomeView";
import { PeopleView } from "./PeopleView";
import { MyRecord, PersonView } from "./PersonView";
import "./populus.css";
import { SetupView } from "./SetupView";
import type { Choices } from "./types";

const ChoicesContext = createContext<Choices | null>(null);

export function useChoices(): Choices {
  return use(ChoicesContext)!;
}

const MENU: Record<string, string> = { home: "Overview", people: "People", chart: "Organization", setup: "Setup" };
const WITHIN: Record<string, string> = { person: "people", hire: "people" };

/** HR: everyone's record. It uses the parts of timekeeping and payroll, which work from the same people. */
export function PopulusPage({ section, page, path }: { section: Section; page: PageCard; path: string }) {
  const [revision, setRevision] = useState(0);
  const { data: basics, error } = useLoaded<Basics>(`${path}/basics`, revision);
  const { data: choices } = useLoaded<Choices>(`${path}/choices`);
  const reload = useCallback(() => setRevision((before) => before + 1), []);
  const pay = useMemo<Pay | null>(
    () => (basics ? { tool: "people", path, basics, revision, reload } : null),
    [path, basics, revision, reload],
  );

  if (!pay || !choices) return error ? <p>{explain(error)}</p> : null;
  return (
    <PayContext value={pay}>
      <ChoicesContext value={choices}>
        <div className="plan ledger payroll populus">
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
      </ChoicesContext>
    </PayContext>
  );
}

function MenuBar() {
  const { may } = useRights();
  const view = useView().get("view") || "home";
  const place = WITHIN[view] ?? view;
  return (
    <nav className="ledger-bar" aria-label="Populus">
      <div className="ledger-menus">
        {Object.entries(MENU).filter(([key]) => may("read", placeOf("people", key))).map(([key, name]) => (
          <Go key={key} view={key} className={key === place ? "here" : undefined}>
            {name}
          </Go>
        ))}
      </div>
    </nav>
  );
}

/** With access to only one tab, it takes the place of a home that isn't for you. */
function View() {
  const { basics } = usePay();
  const { may } = useRights();
  const name = useView().get("view");
  if (!basics.sees_everyone) return <Inside name={name} />;
  const shown = name || (may("read", placeOf("people", "home")) ? "home" : "setup");
  return (
    <Tab places={[placeOf("people", shown)]}>
      <Inside name={shown} />
    </Tab>
  );
}

function Inside({ name }: { name: string }) {
  const { basics } = usePay();
  const view = useView();
  const id = view.get("id");
  if (!basics.sees_everyone) {
    if (basics.me) return <MyRecord />;
    return <p className="empty">This shows your own record once an admin has connected your login to you as an employee.</p>;
  }
  switch (name) {
    case "people":
      return <PeopleView />;
    case "person":
      return <PersonView key={id} id={id} />;
    case "hire":
      return <HireView />;
    case "chart":
      return <ChartView />;
    case "setup":
      return <SetupView />;
    default:
      return <HomeView />;
  }
}
