import { useParams } from "react-router";
import type { Section } from "./api";
import { Cards } from "./Cards";
import { Notice } from "./Notice";
import { useTitle } from "./useTitle";

export function SectionPage({ sections }: { sections: Section[] }) {
  const { section: slug } = useParams();
  const section = sections.find((candidate) => candidate.slug === slug);
  useTitle(section?.name ?? "");
  if (!section) return <Notice title="There's no page here" />;

  return (
    <>
      <h1>{section.name}</h1>
      <p className="lead">{section.summary}</p>
      {section.pages.length > 0 ? (
        <Cards section={section} pages={section.pages} />
      ) : (
        <div className="empty">
          <p>This part of OrinWon isn't built yet.</p>
        </div>
      )}
    </>
  );
}
