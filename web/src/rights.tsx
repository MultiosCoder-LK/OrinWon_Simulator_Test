import { createContext, use, useMemo, type ReactNode } from "react";
import type { Section } from "./api";

/** How much someone can do in a place. "own" is only what is about themselves. */
export type Level = "none" | "own" | "read" | "full";
const ORDER: Level[] = ["none", "own", "read", "full"];

interface Rights {
  /** What the person can do in an application, or in one of its tabs: "accounting/accounting-system/bills". */
  level: (place: string) => Level;
  may: (level: Level, ...places: string[]) => boolean;
  isAdmin: boolean;
}

const RightsContext = createContext<Rights>({ level: () => "none", may: () => false, isAdmin: false });

/** The server checks every call. This only keeps what wouldn't work off the screen. */
export function RightsProvider({ sections, isAdmin, children }: { sections: Section[]; isAdmin: boolean; children: ReactNode }) {
  const rights = useMemo<Rights>(() => {
    const levels = new Map<string, Level>();
    for (const section of sections) {
      for (const page of section.pages) {
        levels.set(`${section.slug}/${page.slug}`, page.level);
        for (const [area, level] of Object.entries(page.areas)) levels.set(`${section.slug}/${page.slug}/${area}`, level);
      }
    }
    const level = (place: string) => levels.get(place) ?? "none";
    return { level, isAdmin, may: (wanted, ...places) => places.some((place) => ORDER.indexOf(level(place)) >= ORDER.indexOf(wanted)) };
  }, [sections, isAdmin]);
  return <RightsContext value={rights}>{children}</RightsContext>;
}

export function useRights(): Rights {
  return use(RightsContext);
}

/**
 * Shows a tab as far as someone may use it. With read access, everything marked data-writes is
 * hidden, which is every button that changes something.
 */
export function Tab({ places, children }: { places: string[]; children: ReactNode }) {
  const { may } = useRights();
  if (!may("read", ...places)) return <p className="empty">You don't have access to this. An admin can give it to you.</p>;
  if (may("full", ...places)) return children;
  return (
    <div className="plan read-only">
      <p className="hint">You can look at this, but not change it.</p>
      {children}
    </div>
  );
}
