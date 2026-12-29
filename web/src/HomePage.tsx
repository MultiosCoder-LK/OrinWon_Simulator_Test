import { Link, useSearchParams } from "react-router";
import type { PageCard, Section } from "./api";
import { Cards } from "./Cards";
import { SectionIcon } from "./icons";
import { useTitle } from "./useTitle";

export function HomePage({ sections }: { sections: Section[] }) {
  const [params] = useSearchParams();
  const query = params.get("q") ?? "";
  useTitle("");

  if (query) return <Results sections={sections} query={query} />;
  return (
    <>
      <h1>Home</h1>
      {sections.length === 0 && <p className="lead">Nothing is open to you yet. Ask an admin to put you in a user group.</p>}
      <ul className="section-list">
        {sections.map((section) => (
          <li key={section.slug} className="card section-card">
            <SectionIcon name={section.icon} size={26} />
            <h2>
              <Link to={`/${section.slug}`}>{section.name}</Link>
            </h2>
            <p>{section.summary}</p>
            <span className="count">{countPages(section.pages)}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

function countPages(pages: PageCard[]): string {
  const ready = pages.filter((page) => page.ready).length;
  const planned = pages.length - ready;
  if (!pages.length) return "Empty";
  return [ready && `${ready} ready`, planned && `${planned} planned`].filter(Boolean).join(", ");
}

function Results({ sections, query }: { sections: Section[]; query: string }) {
  const words = query.toLowerCase().split(/\s+/);
  const found = sections
    .map((section) => ({ section, pages: section.pages.filter((page) => matches(section, page, words)) }))
    .filter(({ pages }) => pages.length > 0);
  const count = found.reduce((sum, { pages }) => sum + pages.length, 0);

  return (
    <>
      <h1>Search</h1>
      <p className="lead" role="status">
        {count === 1 ? "1 page matches" : `${count} pages match`} “{query}”
      </p>
      {count === 0 && (
        <p>
          Try a different word, or <Link to="/">go to Home</Link>.
        </p>
      )}
      {found.map(({ section, pages }) => (
        <section key={section.slug} className="group">
          <h2>{section.name}</h2>
          <Cards section={section} pages={pages} />
        </section>
      ))}
    </>
  );
}

function matches(section: Section, page: PageCard, words: string[]): boolean {
  const text = [section.name, page.name, page.summary, ...page.tags].join(" ").toLowerCase();
  return words.every((word) => text.includes(word));
}
