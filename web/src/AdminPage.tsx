import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { explain, post, type User } from "./api";
import { GroupsPanel } from "./GroupsPanel";
import { useLoaded } from "./useLoaded";
import { useSubmit } from "./useSubmit";
import { useTitle } from "./useTitle";

interface Person extends User {
  id: number;
  created_at: string;
}

const PANELS = { people: "Accounts", groups: "User groups" };

export function AdminPage({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const panel = params.get("view") === "groups" ? "groups" : "people";
  useTitle("Admin page");
  return (
    <>
      <h1>Admin page</h1>
      <nav className="admin-views" aria-label="Admin page">
        {(Object.keys(PANELS) as (keyof typeof PANELS)[]).map((key) => (
          <button key={key} type="button" aria-current={key === panel ? "page" : undefined} onClick={() => setParams(key === "people" ? {} : { view: key })}>
            {PANELS[key]}
          </button>
        ))}
      </nav>
      {panel === "groups" ? <GroupsPanel /> : <AccountsPanel user={user} />}
    </>
  );
}

/** Everyone with an account, and what an admin can do for them. */
function AccountsPanel({ user }: { user: User }) {
  const { data: people, error: loadError } = useLoaded<Person[]>("/api/admin/users");
  const { busy, error, submit } = useSubmit();
  const [outcome, setOutcome] = useState("");
  const [resetting, setResetting] = useState<Person>();

  function run(person: Person, action: "passcode" | "private-key", done: string) {
    setOutcome("");
    void submit(async () => {
      await post(`/api/admin/users/${person.id}/${action}`);
      setOutcome(done);
    });
  }

  if (loadError) return <p>{explain(loadError)}</p>;
  if (!people) return null;
  return (
    <>
      <p className="lead">{people.length === 1 ? "1 account" : `${people.length} accounts`}</p>
      <p className="outcome" role="status">
        {outcome}
      </p>
      <p className="error" role="alert">
        {error}
      </p>
      <div className="table-frame" tabIndex={0} role="region" aria-label="Accounts">
        <table className="people">
          <thead>
            <tr>
              <th scope="col">Email</th>
              <th scope="col">Username</th>
              <th scope="col">Admin</th>
              <th scope="col">Joined</th>
              <th scope="col">
                <span className="visually-hidden">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {people.map((person) => (
              <tr key={person.id}>
                <td>{person.email}</td>
                <td data-label="Username">{person.username ?? "None"}</td>
                <td data-label="Admin">{person.is_admin ? "Y" : "N"}</td>
                <td data-label="Joined">
                  {new Date(person.created_at).toLocaleDateString(undefined, { dateStyle: "medium" })}
                </td>
                <td className="actions">
                  <button
                    type="button"
                    className="button button-quiet"
                    disabled={busy}
                    aria-label={`Send passcode to ${person.email}`}
                    onClick={() => run(person, "passcode", `Sent a new passcode to ${person.email}.`)}
                  >
                    Send passcode
                  </button>
                  <button
                    type="button"
                    className="button button-quiet"
                    disabled={busy}
                    aria-label={`Reset private key for ${person.email}`}
                    onClick={() => setResetting(person)}
                  >
                    Reset private key
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {resetting && (
        <ResetDialog
          email={resetting.email}
          isYou={resetting.email === user.email}
          onConfirm={() =>
            run(resetting, "private-key", `Reset the private key for ${resetting.email} and emailed the new one.`)
          }
          onClose={() => setResetting(undefined)}
        />
      )}
    </>
  );
}

interface ResetDialogProps {
  email: string;
  isYou: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

function ResetDialog({ email, isYou, onConfirm, onClose }: ResetDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);

  return (
    <dialog ref={dialog} aria-labelledby="reset-title" aria-describedby="reset-text" onClose={onClose}>
      <h2 id="reset-title">Reset this private key?</h2>
      <p id="reset-text">
        {email} gets a new key by email. The old key stops working, and they're logged out everywhere.
        {isYou && " This is your own account, so you'll need the new key to log in again."}
      </p>
      {/* Both buttons close the dialog, and so does Escape. Only the second does anything else. */}
      <form method="dialog">
        <button className="button button-quiet">Cancel</button>
        <button className="button" onClick={onConfirm}>
          Reset and email
        </button>
      </form>
    </dialog>
  );
}
