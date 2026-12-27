import { useState } from "react";
import { post, type User } from "./api";
import { useSubmit } from "./useSubmit";
import { useTitle } from "./useTitle";

export function AccountPage({ user, onChange }: { user: User; onChange: () => Promise<void> }) {
  const [username, setUsername] = useState(user.username ?? "");
  const [saved, setSaved] = useState(false);
  const { busy, error, submit } = useSubmit();
  useTitle("Your account");

  return (
    <>
      <h1>Your account</h1>
      <p className="lead">{user.email}</p>
      <form
        className="panel account-form"
        onSubmit={(event) => {
          event.preventDefault();
          setSaved(false);
          void submit(async () => {
            await post("/api/username", { username });
            await onChange();
            setSaved(true);
          });
        }}
      >
        <div className="form-row">
          <label htmlFor="username">Username</label>
          <input
            id="username"
            className="input"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={30}
            aria-describedby="username-hint"
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
          <p id="username-hint" className="hint">
            You can log in with this instead of your email address.
          </p>
        </div>
        <p className="error" role="alert">
          {error}
        </p>
        <button className="button" disabled={busy}>
          Save username
        </button>
        <span className="saved" role="status">
          {saved && "Username saved"}
        </span>
      </form>
    </>
  );
}
