import { ChevronDown, ChevronRight, Plus, Search, X } from "lucide-react";
import { useId, useState } from "react";
import { useSearchParams } from "react-router";
import { explain, post } from "./api";
import { Dialog } from "./budget/Dialog";
import type { Level } from "./rights";
import { useLoaded } from "./useLoaded";
import { useSubmit } from "./useSubmit";

interface Place {
  place: string;
  name: string;
}
interface Application extends Place {
  own: boolean;
  areas: (Place & { menu: string })[];
}
interface SectionPlace extends Place {
  own: boolean;
  pages: Application[];
}
type AccessMap = Record<string, Level>;
interface Group {
  id: number;
  name: string;
  summary: string;
  access: AccessMap;
  members: string[];
}
interface Person {
  key: string;
  name: string;
  detail: string;
  has_login: boolean;
  is_admin: boolean;
}
interface Everything {
  groups: Group[];
  people: Person[];
  sections: SectionPlace[];
}

const NAMES: Record<Level, string> = {
  full: "Full access",
  read: "Read only",
  own: "Own records only",
  none: "Unavailable",
};

/** What a place gets: its own level, or that of the application or section it is in. */
function levelOf(access: AccessMap, place: string): Level {
  for (let at = place; at; at = at.slice(0, Math.max(at.lastIndexOf("/"), 0))) {
    if (access[at]) return access[at];
  }
  return "none";
}

/** The groups that decide what people who aren't admins can open. */
export function GroupsPanel() {
  const [revision, setRevision] = useState(0);
  const { data, error } = useLoaded<Everything>("/api/admin/groups", revision);
  const [params, setParams] = useSearchParams();
  const chosen = params.get("group");
  const open = (group: string | null) => setParams(group ? { view: "groups", group } : { view: "groups" });
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const group = data.groups.find((known) => String(known.id) === chosen);
  if (group || chosen === "new") {
    return (
      <GroupForm
        key={chosen}
        group={group}
        data={data}
        onDone={() => {
          setRevision((before) => before + 1);
          open(null);
        }}
        onCancel={() => open(null)}
      />
    );
  }
  const placed = new Set(data.groups.flatMap((known) => known.members));
  const waiting = data.people.filter((person) => person.has_login && !person.is_admin && !placed.has(person.key));
  const names = new Map(data.people.map((person) => [person.key, person.name]));
  return (
    <>
      <div className="groups-head">
        <p className="hint">
          A group decides which sections, applications and tabs its people can open. People in no group can't open anything. Admins can
          always open everything.
        </p>
        <button type="button" className="button with-icon" onClick={() => open("new")}>
          <Plus size={18} aria-hidden />
          New group
        </button>
      </div>
      {waiting.length > 0 && (
        <p className="groups-waiting" role="status">
          {waiting.length === 1 ? "1 person is" : `${waiting.length} people are`} in no group and can't open anything:{" "}
          {waiting.slice(0, 6).map((person) => person.name).join(", ")}
          {waiting.length > 6 && "…"}
        </p>
      )}
      {data.groups.length === 0 && <p className="empty">No groups yet.</p>}
      <ul className="group-list">
        {data.groups.map((known) => (
          <li key={known.id} className="card">
            <h2>
              <button type="button" onClick={() => open(String(known.id))}>
                {known.name}
              </button>
            </h2>
            {known.summary && <p>{known.summary}</p>}
            <dl className="group-levels">
              {data.sections.map((section) => (
                <div key={section.place}>
                  <dt>{section.name}</dt>
                  <dd className={`level level-${summary(known.access, section).level}`}>{summary(known.access, section).text}</dd>
                </div>
              ))}
            </dl>
            <p className="count">
              {known.members.length === 0
                ? "Nobody is in it yet"
                : `${known.members.length === 1 ? "1 person" : `${known.members.length} people`}: ${known.members.slice(0, 4).map((key) => names.get(key)).join(", ")}${known.members.length > 4 ? "…" : ""}`}
            </p>
          </li>
        ))}
      </ul>
    </>
  );
}

function inside(section: SectionPlace): string[] {
  return section.pages.flatMap((page) => [page.place, ...page.areas.map((area) => area.place)]);
}

function summary(access: AccessMap, section: SectionPlace): { level: Level; text: string } {
  const level = levelOf(access, section.place);
  const other = inside(section).filter((place) => access[place] && access[place] !== level);
  return { level, text: other.length ? `${NAMES[level]}, except ${other.length}` : NAMES[level] };
}

interface FormProps {
  group?: Group;
  data: Everything;
  onDone: () => void;
  onCancel: () => void;
}

function GroupForm({ group, data, onDone, onCancel }: FormProps) {
  const id = useId();
  const [name, setName] = useState(group?.name ?? "");
  const [about, setAbout] = useState(group?.summary ?? "");
  const [access, setAccess] = useState<AccessMap>(group?.access ?? {});
  const [members, setMembers] = useState(group?.members ?? []);
  const [deleting, setDeleting] = useState(false);
  const { busy, error, submit } = useSubmit();
  // Sections that aren't on the website yet are kept by the server.
  const known = new Set(data.sections.flatMap((section) => [section.place, ...inside(section)]));

  function set(place: string, level: Level | "") {
    setAccess((before) => {
      const after = { ...before };
      if (level) after[place] = level;
      else delete after[place];
      return after;
    });
  }

  return (
    <form
      className="group-form"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(async () => {
          const shown = Object.fromEntries(Object.entries(access).filter(([place]) => known.has(place)));
          await post(`/api/admin/groups${group ? `/${group.id}` : ""}`, { name, summary: about, access: shown, members });
          onDone();
        });
      }}
    >
      <header className="groups-head">
        <h2>{group ? group.name : "New group"}</h2>
        <div className="group-actions">
          {group && (
            <button type="button" className="button button-quiet" onClick={() => setDeleting(true)}>
              Delete
            </button>
          )}
          <button type="button" className="button button-quiet" onClick={onCancel}>
            Cancel
          </button>
          <button className="button" disabled={busy}>
            Save
          </button>
        </div>
      </header>
      <p className="error" role="alert">
        {error}
      </p>
      <section className="panel group-names">
        <div className="form-row">
          <label htmlFor={`${id}name`}>Name</label>
          <input id={`${id}name`} className="input" required maxLength={60} value={name} onChange={(event) => setName(event.target.value)} />
        </div>
        <div className="form-row">
          <label htmlFor={`${id}about`}>What it is for</label>
          <input id={`${id}about`} className="input" maxLength={300} value={about} onChange={(event) => setAbout(event.target.value)} />
        </div>
      </section>
      <section className="panel">
        <h3>Access</h3>
        <p className="hint">Choose a level for a whole section, then change single applications or tabs where they differ.</p>
        <div className="access">
          {data.sections.map((section) => (
            <SectionAccess key={section.place} section={section} access={access} onSet={set} />
          ))}
        </div>
      </section>
      <Members people={data.people} members={members} onChange={setMembers} />
      {deleting && group && (
        <Dialog
          title={`Delete ${group.name}?`}
          action="Delete"
          onSubmit={async () => {
            await post(`/api/admin/groups/${group.id}/delete`);
            onDone();
          }}
          onClose={() => setDeleting(false)}
        >
          <p>
            {group.members.length > 0 && "Its people can't open anything any more, unless they are in another group. "}
            This can't be undone.
          </p>
        </Dialog>
      )}
    </form>
  );
}

interface AccessProps {
  access: AccessMap;
  onSet: (place: string, level: Level | "") => void;
}

function SectionAccess({ section, access, onSet }: { section: SectionPlace } & AccessProps) {
  const different = inside(section).filter((place) => access[place]).length;
  const [open, setOpen] = useState(different > 0);
  return (
    <div className="access-section">
      <div className="access-row">
        <button type="button" className="access-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? <ChevronDown size={18} aria-hidden /> : <ChevronRight size={18} aria-hidden />}
          <strong>{section.name}</strong>
          {!open && different > 0 && <span className="hint">{different} different</span>}
        </button>
        <LevelSelect name={section.name} place={section.place} own={section.own} access={access} onSet={onSet} />
      </div>
      {open &&
        section.pages.map((page) => (
          <div key={page.place} className="access-page">
            <div className="access-row">
              <span>{page.name}</span>
              <LevelSelect name={page.name} place={page.place} own={page.own} within={section.name} access={access} onSet={onSet} />
            </div>
            {page.areas.map((area) => (
              <div key={area.place} className="access-row access-area">
                <span>
                  {area.menu && <span className="hint">{area.menu} › </span>}
                  {area.name}
                </span>
                <LevelSelect name={`${page.name}, ${area.name}`} place={area.place} own={false} within={page.name} access={access} onSet={onSet} />
              </div>
            ))}
          </div>
        ))}
    </div>
  );
}

function LevelSelect({ name, place, own, within, access, onSet }: { name: string; place: string; own: boolean; within?: string } & AccessProps) {
  const above = within ? levelOf(access, place.slice(0, place.lastIndexOf("/"))) : "none";
  const levels = (Object.keys(NAMES) as Level[]).filter((level) => level !== "own" || own);
  const level = levelOf(access, place);
  return (
    <select
      className={`input level-select level-${level}${within && !access[place] ? " level-same" : ""}`}
      aria-label={`Access to ${name}`}
      value={access[place] ?? (within ? "" : "none")}
      onChange={(event) => onSet(place, event.target.value as Level | "")}
    >
      {within && <option value="">{NAMES[above]}, like {within}</option>}
      {levels.map((known) => (
        <option key={known} value={known}>
          {NAMES[known]}
        </option>
      ))}
    </select>
  );
}

function Members({ people, members, onChange }: { people: Person[]; members: string[]; onChange: (members: string[]) => void }) {
  const [text, setText] = useState("");
  const wanted = text.trim().toLowerCase();
  const inGroup = people.filter((person) => members.includes(person.key));
  const found = people.filter((person) => !members.includes(person.key) && `${person.name} ${person.detail}`.toLowerCase().includes(wanted));
  return (
    <section className="panel">
      <h3>People</h3>
      <p className="hint">Employees without a login can be added now. The group applies once their login is connected in Populus.</p>
      {inGroup.length === 0 ? (
        <p>Nobody is in this group yet.</p>
      ) : (
        <ul className="member-list">
          {inGroup.map((person) => (
            <li key={person.key}>
              <span>
                {person.name}
                <span className="hint">
                  {" "}
                  {person.detail}
                  {person.is_admin && ". An admin, so the group doesn't limit them"}
                </span>
              </span>
              <button
                type="button"
                className="icon-button"
                aria-label={`Take ${person.name} out`}
                onClick={() => onChange(members.filter((key) => key !== person.key))}
              >
                <X size={18} aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
      <label className="search member-search">
        <Search size={18} strokeWidth={1.75} aria-hidden />
        <input
          type="search"
          aria-label="Find people to add"
          placeholder="Find people to add"
          value={text}
          onChange={(event) => setText(event.target.value)}
          // Enter would save the whole group.
          onKeyDown={(event) => event.key === "Enter" && event.preventDefault()}
        />
      </label>
      <ul className="member-list member-found">
        {found.slice(0, wanted ? 20 : 6).map((person) => (
          <li key={person.key}>
            <span>
              {person.name}
              <span className="hint"> {person.detail}</span>
            </span>
            <button type="button" className="button button-quiet" aria-label={`Add ${person.name}`} onClick={() => onChange([...members, person.key])}>
              Add
            </button>
          </li>
        ))}
      </ul>
      {found.length === 0 && <p className="hint">Nobody else matches.</p>}
      {found.length > (wanted ? 20 : 6) && <p className="hint">Type a name to find the others.</p>}
    </section>
  );
}
