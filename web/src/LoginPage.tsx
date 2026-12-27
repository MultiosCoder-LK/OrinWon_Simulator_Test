import { useState, type ReactNode } from "react";
import { post, type Session } from "./api";
import { Brand } from "./Brand";
import { useSubmit } from "./useSubmit";
import { useTitle } from "./useTitle";

type Step = "account" | "passcode" | "register" | "registered";

interface Props {
  session: Session;
  onLogin: () => Promise<void>;
}

const EXAMPLE = "grace.holloway@larkhaven.example";

/** Logging in takes two steps: ask for a passcode, then enter it with your key. */
export function LoginPage({ session, onLogin, onBack }: Props & { onBack: () => void }) {
  const [step, setStep] = useState<Step>("account");
  // Kept between steps, so registering or going back doesn't mean retyping it.
  const [account, setAccount] = useState(EXAMPLE);
  useTitle(step === "register" || step === "registered" ? "Create account" : "Log in");

  return (
    <div className="login">
      <header>
        <Brand />
      </header>
      <main className="login-card">
        {step === "account" && <AccountStep account={account} setAccount={setAccount} go={setStep} />}
        {step === "passcode" && <PasscodeStep account={account} session={session} go={setStep} onLogin={onLogin} />}
        {step === "register" && <RegisterStep email={account} setEmail={setAccount} go={setStep} />}
        {step === "registered" && (
          <>
            <h1>Check your email</h1>
            <p>
              We sent a message to <strong>{account}</strong> with your private key. Save the key in a password manager.
              You need it every time you log in, and we send it only once.
            </p>
            <button type="button" className="button" onClick={() => setStep("account")}>
              Continue to log in
            </button>
          </>
        )}
        {!session.email_ready && (
          <p className="setup-note">
            The demo sends no email. Open <strong>Emails</strong> at the top to read the messages, with the passcode and
            the private key in them.
          </p>
        )}
        <button type="button" className="text-button" onClick={onBack}>
          Back to the start of the demo
        </button>
      </main>
    </div>
  );
}

interface FormProps {
  title: string;
  action: string;
  onSubmit: () => Promise<unknown>;
  children: ReactNode;
}

function StepForm({ title, action, onSubmit, children }: FormProps) {
  const { busy, error, submit } = useSubmit();
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void submit(onSubmit);
      }}
    >
      <h1>{title}</h1>
      {children}
      <p className="error" role="alert">
        {error}
      </p>
      <button className="button" disabled={busy}>
        {action}
      </button>
    </form>
  );
}

interface AccountStepProps {
  account: string;
  setAccount: (account: string) => void;
  go: (step: Step) => void;
}

function AccountStep({ account, setAccount, go }: AccountStepProps) {
  return (
    <>
      <StepForm
        title="Log in"
        action="Email me a passcode"
        onSubmit={async () => {
          await post("/api/passcode", { account });
          go("passcode");
        }}
      >
        <div className="form-row">
          <label htmlFor="account">Username or email</label>
          <input
            id="account"
            className="input"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            required
            autoFocus
            value={account}
            onChange={(event) => setAccount(event.target.value)}
          />
        </div>
      </StepForm>
      <p className="switch">
        New here?{" "}
        <button type="button" className="text-button" onClick={() => go("register")}>
          Create an account
        </button>
      </p>
    </>
  );
}

interface RegisterStepProps {
  email: string;
  setEmail: (email: string) => void;
  go: (step: Step) => void;
}

function RegisterStep({ email, setEmail, go }: RegisterStepProps) {
  return (
    <>
      <StepForm
        title="Create account"
        action="Email me a private key"
        onSubmit={async () => {
          await post("/api/register", { email });
          go("registered");
        }}
      >
        <div className="form-row">
          <label htmlFor="email">Email address</label>
          <input
            id="email"
            className="input"
            type="email"
            autoComplete="email"
            required
            autoFocus
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>
      </StepForm>
      <p className="switch">
        Already have an account?{" "}
        <button type="button" className="text-button" onClick={() => go("account")}>
          Log in
        </button>
      </p>
    </>
  );
}

interface PasscodeStepProps extends Props {
  account: string;
  go: (step: Step) => void;
}

function PasscodeStep({ account, session, go, onLogin }: PasscodeStepProps) {
  const [passcode, setPasscode] = useState("");
  const [privateKey, setPrivateKey] = useState("");

  return (
    <>
      <StepForm
        title="Enter your passcode"
        action="Log in"
        onSubmit={async () => {
          await post("/api/login", { account, passcode, private_key: privateKey });
          await onLogin();
        }}
      >
        <p>
          If <strong>{account}</strong> has an account, a 6-character passcode is on its way by email. It works for 10
          minutes.
        </p>
        {/* Lets password managers file the private key under the right account. */}
        <input type="text" name="username" autoComplete="username" value={account} readOnly hidden />
        <div className="form-row">
          <label htmlFor="passcode">Passcode</label>
          <input
            id="passcode"
            className="input passcode"
            autoComplete="one-time-code"
            autoCapitalize="characters"
            spellCheck={false}
            required
            autoFocus
            value={passcode}
            onChange={(event) => setPasscode(event.target.value.toUpperCase())}
          />
        </div>
        <div className="form-row">
          <label htmlFor="private-key">Private key</label>
          <input
            id="private-key"
            className="input"
            type="password"
            autoComplete="current-password"
            required
            value={privateKey}
            onChange={(event) => setPrivateKey(event.target.value)}
          />
        </div>
      </StepForm>
      <p className="switch">
        No email after a minute?{" "}
        <button type="button" className="text-button" onClick={() => go("account")}>
          Ask again
        </button>
      </p>
      <details>
        <summary>Lost your private key?</summary>
        <p>
          It can't be recovered. Write to{" "}
          {session.admin_email ? <a href={`mailto:${session.admin_email}`}>{session.admin_email}</a> : "the administrator"}{" "}
          to have it replaced.
        </p>
      </details>
    </>
  );
}
