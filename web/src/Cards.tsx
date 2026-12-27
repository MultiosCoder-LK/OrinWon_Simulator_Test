import { Link } from "react-router";
import type { PageCard, Section } from "./api";

export function Cards({ section, pages }: { section: Section; pages: PageCard[] }) {
  return (
    <ul className="cards">
      {pages.map((page) => (
        <li key={page.slug} className={page.ready ? "card" : "card card-planned"}>
          <h3>{page.ready ? <Link to={`/${section.slug}/${page.slug}`}>{page.name}</Link> : page.name}</h3>
          <p>{page.summary}</p>
          {!page.ready && <span className="chip">Not built yet</span>}
        </li>
      ))}
    </ul>
  );
}
