import { ChevronDown, Plus, Search } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate } from "react-router";
import { explain, get, type PageCard, type Section } from "../api";
import { Tab, useRights } from "../rights";
import { useLoaded } from "../useLoaded";
import { AccountsView } from "./AccountsView";
import { Form1099View, Forms1099View } from "./Forms1099View";
import { dollars } from "./amounts";
import { CashView } from "./CashView";
import { to, Go, LedgerContext, mayLeave, placesOf, useLedger, useMay, useView, type Ledger } from "./context";
import { EntryView } from "./EntryView";
import { HomeView } from "./HomeView";
import { ListView } from "./ListView";
import { Menu } from "./Parts";
import { PartiesView, PartyView } from "./PartiesView";
import { PaymentView } from "./PaymentView";
import { ReconcileView } from "./ReconcileView";
import { ReconciliationView } from "./ReconciliationView";
import { RegisterView } from "./RegisterView";
import { ReportView } from "./ReportView";
import { SetupView } from "./SetupView";
import { TypesView } from "./TypesView";
import { TransactionView } from "./TransactionView";
import { KINDS, PARTIES, REPORTS, type Basics, type Found, type Kind, type PartyKind, type ReportName } from "./types";

/** The accounting system: a menu bar on top, and one view below it. */
export function LedgerPage({ section, page, path }: { section: Section; page: PageCard; path: string }) {
  const [revision, setRevision] = useState(0);
  const unsaved = useRef(false);
  const { data: basics, error } = useLoaded<Basics>(`${path}/basics`, revision);
  const reload = useCallback(() => setRevision((before) => before + 1), []);
  const ledger = useMemo<Ledger | null>(
    () => (basics ? { path, basics, revision, reload, unsaved } : null),
    [path, basics, revision, reload],
  );

  if (!ledger) return error ? <p>{explain(error)}</p> : null;
  return (
    <LedgerContext value={ledger}>
      <div className="plan ledger">
        <header className="ledger-head">
          <p className="crumb">
            <Link to={`/${section.slug}`}>{section.name}</Link>
          </p>
          <h1>{page.name}</h1>
          <span className="company">{ledger.basics.settings.company}</span>
        </header>
        <MenuBar />
        <Allowed />
      </div>
    </LedgerContext>
  );
}

/** The view in the address, or the first one you can open when that is the overview and it isn't for you. */
function Allowed() {
  const view = useView();
  const may = useMay();
  const { may: mayOpen } = useRights();
  const name = view.get("view");
  const kind = view.get("kind");
  if ((!name || name === "home") && !may("read", "home")) {
    const first = ["transactions", "parties", "accounts", "1099s", "reconcile", "report", "setup"].find((other) => mayOpen("read", ...placesOf(other)));
    if (first) return <Navigate to={to(first, first === "parties" ? { kind: may("read", "customer") ? "customer" : "vendor" } : {})} replace />;
  }
  // These two have parts of several tabs, and hide what is not for you themselves.
  if (name === "transaction" || name === "party" || !name || name === "home") return <View />;
  if (name === "new" && !mayOpen("full", ...placesOf(name, kind))) {
    return <p className="empty">You don't have access to enter this. An admin can give it to you.</p>;
  }
  return (
    <Tab places={placesOf(name, name === "parties" ? kind || "customer" : kind)}>
      <View />
    </Tab>
  );
}

function View() {
  const view = useView();
  const id = view.get("id");
  const kind = view.get("kind") as Kind;
  // Each form and record starts over when it is for something else.
  const key = ["kind", "id", "party", "copy", "reverse", "pay"].map(view.get).join("/");
  switch (view.get("view")) {
    case "transactions":
      return <ListView />;
    case "transaction":
      return <TransactionView key={key} id={id} />;
    case "new":
      return kind === "payment" || kind === "bill_payment" ? (
        <PaymentView key={key} kind={kind} />
      ) : (
        <EntryView key={key} kind={kind === "invoice" || kind === "bill" ? kind : "journal"} />
      );
    case "parties":
      return <PartiesView key={kind} kind={view.get("kind") === "vendor" ? "vendor" : "customer"} />;
    case "party":
      return <PartyView key={key} id={id} />;
    case "accounts":
      return <AccountsView />;
    case "types":
      return <TypesView />;
    case "1099s":
      return <Forms1099View />;
    case "1099":
      return <Form1099View key={`${key}/${view.get("year")}`} id={id} year={view.get("year")} />;
    case "register":
      return <RegisterView />;
    case "reconcile":
      return <ReconcileView key={view.get("account")} account={view.get("account")} />;
    case "reconciliation":
      return <ReconciliationView key={key} id={id} />;
    case "cash":
      return <CashView />;
    case "report":
      return <ReportView />;
    case "setup":
      return <SetupView />;
    default:
      return <HomeView />;
  }
}

/** Which menu a view belongs to. */
const PLACES: Record<string, string> = {
  transactions: "transactions",
  transaction: "transactions",
  new: "transactions",
  parties: "lists",
  party: "lists",
  accounts: "lists",
  types: "lists",
  "1099s": "1099s",
  "1099": "1099s",
  register: "reports",
  reconcile: "reconcile",
  reconciliation: "reconcile",
  report: "reports",
  cash: "reports",
  setup: "setup",
};

function MenuBar() {
  const { get: read } = useView();
  const may = useMay();
  const kinds = (Object.keys(KINDS) as Kind[]).filter((kind) => may("read", kind));
  const parties = (Object.keys(PARTIES) as PartyKind[]).filter((kind) => may("read", kind));
  const news = (["invoice", "payment", "bill", "bill_payment", "journal"] as Kind[]).filter((kind) => may("full", kind));
  const newParties = parties.filter((kind) => may("full", kind));
  const showsReports = may("read", "reports");
  const place = PLACES[read("view")] ?? "home";
  const at = (name: string) => (name === place ? "here" : undefined);
  const drop = (name: string) => (
    <>
      {name}
      <ChevronDown size={16} aria-hidden />
    </>
  );
  return (
    <nav className="ledger-bar" aria-label="Accounting">
      <div className="ledger-menus">
        <Go view="home" className={at("home")}>
          Home
        </Go>
        {kinds.length > 0 && <Menu label={drop("Transactions")} className={at("transactions")}>
          <Go view="transactions">All transactions</Go>
          {kinds.map((kind) => (
            <div key={kind} className="menu-row">
              <Go view="transactions" params={{ kind }}>
                {KINDS[kind].plural}
              </Go>
              <Go view="new" params={{ kind }}>
                New<span className="visually-hidden"> {KINDS[kind].name.toLowerCase()}</span>
              </Go>
            </div>
          ))}
        </Menu>}
        {(parties.length > 0 || may("read", "accounts", "types")) && <Menu label={drop("Lists")} className={at("lists")}>
          {parties.map((kind) => (
            <Go key={kind} view="parties" params={{ kind }}>
              {PARTIES[kind].plural}
            </Go>
          ))}
          <Go view="accounts">Chart of accounts</Go>
          <Go view="types">Account types</Go>
        </Menu>}
        <Go view="1099s" className={at("1099s")}>
          1099s
        </Go>
        <Go view="reconcile" className={at("reconcile")}>
          Reconcile
        </Go>
        {(showsReports || may("read", "accounts")) && <Menu label={drop("Reports")} className={at("reports")}>
          {showsReports && (Object.keys(REPORTS) as ReportName[]).map((name) => (
            <Go key={name} view="report" params={{ name }}>
              {REPORTS[name]}
            </Go>
          ))}
          <Go view="register">Account register</Go>
        </Menu>}
        <Go view="setup" className={at("setup")}>
          Setup
        </Go>
      </div>
      <Finder />
      {(news.length > 0 || newParties.length > 0) && <Menu
        className="button with-icon"
        label={
          <>
            <Plus size={18} aria-hidden />
            New
          </>
        }
      >
        {news.map((kind) => (
          <Go key={kind} view="new" params={{ kind }}>
            {KINDS[kind].name}
          </Go>
        ))}
        {newParties.map((kind) => (
          <Go key={kind} view="parties" params={{ kind, add: 1 }}>
            {PARTIES[kind].name}
          </Go>
        ))}
      </Menu>}
    </nav>
  );
}

const VIEWS = { transaction: "transaction", party: "party", account: "register" };

/** Finds transactions, people and accounts while you type. Enter opens the first one. */
function Finder() {
  const { path, unsaved } = useLedger();
  const { go } = useView();
  const [text, setText] = useState("");
  const [found, setFound] = useState<Found[]>();
  const [open, setOpen] = useState(false);
  const frame = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!text.trim()) return setFound(undefined);
    const controller = new AbortController();
    const timer = setTimeout(() => {
      get<Found[]>(`${path}/search?${new URLSearchParams({ q: text })}`, controller.signal).then(setFound, () => {});
    }, 180);
    return () => {
      clearTimeout(timer);
      controller.abort();
      // What was found for other text must not open on Enter.
      setFound(undefined);
    };
  }, [path, text]);

  function finish() {
    setText("");
    setOpen(false);
  }

  return (
    <div
      ref={frame}
      className="finder"
      onBlur={(event) => !frame.current?.contains(event.relatedTarget) && setOpen(false)}
      onKeyDown={(event) => event.key === "Escape" && setOpen(false)}
    >
      <form
        className="search"
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          const first = found?.[0];
          if (!first || !mayLeave(unsaved)) return;
          go(VIEWS[first.type], first.type === "account" ? { account: first.id } : { id: first.id });
          finish();
        }}
      >
        <Search size={18} strokeWidth={1.75} aria-hidden />
        <input
          type="search"
          aria-label="Find a transaction, customer, vendor or account"
          placeholder="Find INV1003, a customer, an account…"
          value={text}
          onFocus={() => setOpen(true)}
          onChange={(event) => {
            setText(event.target.value);
            setOpen(true);
          }}
        />
      </form>
      {open && found && (
        <div className="menu-list finder-list">
          {found.map((item) => (
            <Go
              key={`${item.type}${item.id}`}
              view={VIEWS[item.type]}
              params={item.type === "account" ? { account: item.id } : { id: item.id }}
              onClick={finish}
            >
              <span>
                {item.name}
                <span className="hint">{item.detail}</span>
              </span>
              {item.total !== null && <span>{dollars(item.total)}</span>}
            </Go>
          ))}
          {found.length === 0 && <p className="hint">Nothing found.</p>}
        </div>
      )}
    </div>
  );
}
