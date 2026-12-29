import { useCallback, useEffect, useState } from "react";
import { Route, Routes } from "react-router";
import { AccountPage } from "./AccountPage";
import { AdminPage } from "./AdminPage";
import { get, NO_ANSWER, onLoggedOut, post, type Section, type Session } from "./api";
import { DemoBar, DemoStart } from "./demo/Demo";
import { HomePage } from "./HomePage";
import { Layout } from "./Layout";
import { RightsProvider } from "./rights";
import { LoginPage } from "./LoginPage";
import { Notice } from "./Notice";
import { SectionPage } from "./SectionPage";
import { ToolPage } from "./ToolPage";
import { useLoaded } from "./useLoaded";

export function App() {
  const [session, setSession] = useState<Session>();
  const [failed, setFailed] = useState(false);
  const [loggingIn, setLoggingIn] = useState(false);

  const refresh = useCallback(() => get<Session>("/api/session").then(setSession, () => setFailed(true)), []);

  useEffect(() => {
    onLoggedOut(refresh);
    void refresh();
  }, [refresh]);

  if (failed) return <Notice title="OrinWon can't load">{NO_ANSWER}</Notice>;
  if (!session) return null;
  // The address stays the same, so logging in leads to the page you asked for.
  const { user } = session;
  return (
    <>
      <DemoBar user={user} onEnter={refresh} />
      {/* A new key for each person, so that nothing on screen is left from the one before. */}
      {user && <Site key={user.email} user={user} onChange={refresh} />}
      {!user && loggingIn && <LoginPage session={session} onLogin={refresh} onBack={() => setLoggingIn(false)} />}
      {!user && !loggingIn && <DemoStart onEnter={refresh} onLogIn={() => setLoggingIn(true)} />}
    </>
  );
}

function Site({ user, onChange }: { user: NonNullable<Session["user"]>; onChange: () => Promise<void> }) {
  const { data: sections, error } = useLoaded<Section[]>("/api/sections");
  if (error) return <Notice title="OrinWon can't load">{NO_ANSWER}</Notice>;
  if (!sections) return null;

  return (
    <RightsProvider sections={sections} isAdmin={user.is_admin}>
    <Layout sections={sections} user={user} onLogOut={() => post("/api/logout").then(onChange)}>
      <Routes>
        <Route path="/" element={<HomePage sections={sections} />} />
        <Route path="/account" element={<AccountPage user={user} onChange={onChange} />} />
        {user.is_admin && <Route path="/admin" element={<AdminPage user={user} />} />}
        <Route path="/:section" element={<SectionPage sections={sections} />} />
        <Route path="/:section/:page" element={<ToolPage sections={sections} />} />
        <Route path="*" element={<Notice title="There's no page here" />} />
      </Routes>
    </Layout>
    </RightsProvider>
  );
}
