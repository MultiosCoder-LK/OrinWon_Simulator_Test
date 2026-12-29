import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { explain, get, post, type User } from "../api";
import { Brand } from "../Brand";
import { current, startOver, watch } from "./server";
import "./demo.css";

type Who = "admin" | "employee";

/** Shows the website once its server runs. Until then, how far it is. */
export function WhenReady({ children }: { children: ReactNode }) {
  const state = useSyncExternalStore(watch, current);
  if (state.at === "ready") return children;
  return (
    <div className="login">
      <header>
        <Brand />
      </header>
      <main className="login-card">
        {state.at === "failed" ? (
          <>
            <h1>The demo stopped</h1>
            <p>Reload the page to try again. It needs a recent version of Chrome, Edge, Firefox or Safari.</p>
            <p className="hint">{state.reason}</p>
            <button type="button" className="button" onClick={() => window.location.reload()}>
              Reload
            </button>
          </>
        ) : (
          <div role="status" className="demo-starting">
            <h1>Starting the demo</h1>
            <p>
              {state.stage === "Downloading"
                ? "Loading OrinWon into your browser. The first visit takes the longest."
                : "Setting up a made-up company for you."}
            </p>
            <div className="demo-progress" aria-hidden />
          </div>
        )}
      </main>
    </div>
  );
}

/** The first page: choose who to look around as. */
export function DemoStart({ onEnter, onLogIn }: { onEnter: () => Promise<void>; onLogIn: () => void }) {
  const { enter, error } = useEnter(onEnter);
  return (
    <div className="login">
      <header>
        <Brand />
      </header>
      <main className="login-card">
        <h1>Try OrinWon</h1>
        <p>
          Look around a made-up company and change anything you like. It all stays in your browser, so nobody else sees it.
        </p>
        <div className="demo-people">
          <button type="button" className="button" onClick={() => enter("admin")} aria-describedby="as-admin">
            Enter as an admin
          </button>
          <p id="as-admin" className="hint">
            Grace runs the company and sees everything: budgets, accounting, payroll, trips and expenses, everyone's HR record, and who can open what.
          </p>
          <button type="button" className="button button-quiet" onClick={() => enter("employee")} aria-describedby="as-employee">
            Enter as an employee
          </button>
          <p id="as-employee" className="hint">
            Owen can punch in and out and see their own pay, time off, trips, expenses and HR record, but no one else's.
          </p>
        </div>
        <p className="error" role="alert">
          {error}
        </p>
        <p className="switch">
          Want to see how people really log in?{" "}
          <button type="button" className="text-button" onClick={onLogIn}>
            Use the login page
          </button>
        </p>
      </main>
    </div>
  );
}

function useEnter(onEnter: () => Promise<void>) {
  const [error, setError] = useState("");
  const navigate = useNavigate();
  function enter(who: Who): void {
    setError("");
    post(`/demo/enter/${who}`)
      .then(onEnter)
      .then(() => navigate("/"))
      .catch((problem: unknown) => setError(explain(problem)));
  }
  return { enter, error };
}

/** The strip above every page. */
export function DemoBar({ user, onEnter }: { user: User | null; onEnter: () => Promise<void> }) {
  const state = useSyncExternalStore(watch, current);
  const [open, setOpen] = useState<"emails" | "over">();
  const { enter, error } = useEnter(onEnter);
  const other: Who = user?.is_admin ? "employee" : "admin";
  return (
    <div className="demo-bar" role="region" aria-label="Demo">
      <p>
        <strong>Demo</strong>{" "}
        {error ||
          (state.at === "ready" && !state.kept
            ? "The demo is open elsewhere, or this browser keeps nothing. Changes last until you reload or close this tab."
            : "Everything is made up. Your changes stay in this browser.")}
      </p>
      {user && (
        <button type="button" onClick={() => enter(other)}>
          Switch to {other}
        </button>
      )}
      <button type="button" onClick={() => setOpen("emails")}>
        Emails
      </button>
      <button type="button" onClick={() => setOpen("over")}>
        Start over
      </button>
      {open === "emails" && <Emails onClose={() => setOpen(undefined)} />}
      {open === "over" && <StartOver onClose={() => setOpen(undefined)} />}
    </div>
  );
}

function Window({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);
  return (
    <dialog ref={dialog} className="demo-dialog" aria-label={title} onClose={onClose}>
      <h2>{title}</h2>
      {children}
    </dialog>
  );
}

interface Email {
  id: number;
  at: string;
  address: string;
  subject: string;
  body: string;
}

function Emails({ onClose }: { onClose: () => void }) {
  const [emails, setEmails] = useState<Email[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    get<Email[]>("/demo/emails").then(setEmails, (problem: unknown) => setError(explain(problem)));
  }, []);
  return (
    <Window title="Emails" onClose={onClose}>
      <p>The demo sends nothing. These are the messages that people would have received, newest first.</p>
      <p className="error" role="alert">
        {error}
      </p>
      <div className="demo-emails">
        {emails?.map((email, place) => (
          <details key={email.id} open={place === 0}>
            <summary>
              <strong>{email.subject}</strong> to {email.address}, {new Date(email.at).toLocaleString()}
            </summary>
            <pre>{email.body}</pre>
          </details>
        ))}
      </div>
      <form method="dialog">
        <button className="button">Close</button>
      </form>
    </Window>
  );
}

function StartOver({ onClose }: { onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  return (
    <Window title="Start over?" onClose={onClose}>
      <p>Everything you changed is deleted, and the demo starts again with a new example.</p>
      <form method="dialog">
        <button className="button button-quiet">Cancel</button>
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            void startOver();
          }}
        >
          Delete and start over
        </button>
      </form>
    </Window>
  );
}
