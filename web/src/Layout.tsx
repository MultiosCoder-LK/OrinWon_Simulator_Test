import { Search } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate, useSearchParams } from "react-router";
import { AccountMenu } from "./AccountMenu";
import type { Section, User } from "./api";
import { Brand } from "./Brand";
import { SectionIcon } from "./icons";

interface Props {
  sections: Section[];
  user: User;
  onLogOut: () => void;
  children: ReactNode;
}

/** The frame around every page: section tabs, search and your account. */
export function Layout({ sections, user, onLogOut, children }: Props) {
  const tabs = useRef<HTMLElement>(null);
  const { pathname } = useLocation();

  // On a phone the tabs scroll sideways; keep the current one in sight.
  useEffect(() => {
    tabs.current?.querySelector(".active")?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [pathname]);

  return (
    <div className="layout">
      <aside className="side">
        <Link to="/" className="side-brand">
          <Brand />
        </Link>
        <nav ref={tabs} className="tabs" aria-label="Sections">
          <NavLink to="/" end>
            <SectionIcon name="home" />
            Home
          </NavLink>
          {sections.map((section) => (
            <NavLink key={section.slug} to={`/${section.slug}`}>
              <SectionIcon name={section.icon} />
              {section.name}
            </NavLink>
          ))}
        </nav>
      </aside>
      <header className="top">
        <SearchBox />
        <AccountMenu user={user} onLogOut={onLogOut} />
      </header>
      <main className="content">{children}</main>
    </div>
  );
}

function SearchBox() {
  const [params] = useSearchParams();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const query = params.get("q") ?? "";

  // The box owns its text while typing; follow the address when it changes elsewhere.
  useEffect(() => {
    if (input.current && input.current.value.trim() !== query) input.current.value = query;
  }, [query]);

  function search(text: string) {
    const search = text.trim() ? `?${new URLSearchParams({ q: text.trim() })}` : "";
    // Typing on Home refines one search, so Back leaves it in one step.
    navigate({ pathname: "/", search }, { replace: pathname === "/" });
  }

  return (
    <form
      className="search"
      role="search"
      onSubmit={(event) => {
        event.preventDefault();
        search(input.current?.value ?? "");
      }}
    >
      <Search size={18} strokeWidth={1.75} aria-hidden />
      <input
        ref={input}
        type="search"
        aria-label="Search all sections"
        placeholder="Search all sections"
        defaultValue={query}
        onChange={(event) => search(event.target.value)}
      />
    </form>
  );
}
