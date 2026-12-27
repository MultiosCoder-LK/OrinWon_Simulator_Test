import { useState } from "react";
import type { PanelProps } from "./BudgetPage";
import { Select, TreeOptions } from "./Controls";
import { Dialog } from "./Dialog";
import { VersionOptions } from "./PlanPanel";
import { STATEMENTS, type Statement, type Version } from "./types";

type Source = "version" | "average" | "example" | "nothing";

/** Fills a whole version at once, from another version or year. */
export function FillDialog({
  model,
  year,
  send,
  version,
  onClose,
}: PanelProps & { version: Version; onClose: () => void }) {
  const [source, setSource] = useState<Source>("version");
  const [from, setFrom] = useState(model.versions.find((known) => known.kind === "actual")!.id);
  const [fromYear, setFromYear] = useState(model.years.some((known) => known.year === year - 1) ? year - 1 : year);
  const [percent, setPercent] = useState("0");
  // An account's id, a statement, or nothing for every line.
  const [lines, setLines] = useState("");
  const copies = source === "version" || source === "average";

  return (
    <Dialog
      title={`Fill in ${version.name} ${year}`}
      action={source === "nothing" ? "Clear numbers" : "Fill in"}
      onSubmit={() =>
        send("fill", {
          year,
          version: version.id,
          account: lines && !(lines in STATEMENTS) ? Number(lines) : null,
          statement: lines in STATEMENTS ? lines : null,
          source,
          source_version: from,
          source_year: fromYear,
          percent,
        })
      }
      onClose={onClose}
    >
      <p>This replaces the numbers that are there now. You can undo it.</p>
      <Select label="Start from" value={source} onChange={(value) => setSource(value as Source)}>
        <option value="version">Another version or year</option>
        <option value="average">The average month of actuals so far</option>
        <option value="example">Example numbers that fit this setup</option>
        <option value="nothing">Nothing, to clear it</option>
      </Select>
      {copies && (
        <div className="pair">
          {source === "version" && (
            <Select label="Version" value={from} onChange={(id) => setFrom(Number(id))}>
              <VersionOptions versions={model.versions} />
            </Select>
          )}
          <Select label="Year" value={fromYear} onChange={(chosen) => setFromYear(Number(chosen))}>
            {model.years.map((known) => (
              <option key={known.year}>{known.year}</option>
            ))}
          </Select>
        </div>
      )}
      <div className="pair">
        <Select label="Lines" value={lines} onChange={setLines}>
          <option value="">All lines</option>
          {(Object.keys(STATEMENTS) as Statement[]).map((statement) => (
            <optgroup key={statement} label={STATEMENTS[statement]}>
              <option value={statement}>All of the {STATEMENTS[statement].toLowerCase()}</option>
              <TreeOptions
                items={model.accounts.filter((known) => known.statement === statement && known.format !== "percent")}
              />
            </optgroup>
          ))}
        </Select>
        {copies && (
          <div className="pick">
            <label htmlFor="fill-percent">Raise or lower by</label>
            <span className="input input-units">
              <input
                id="fill-percent"
                autoComplete="off"
                value={percent}
                onChange={(event) => setPercent(event.target.value)}
              />
              <span>%</span>
            </span>
          </div>
        )}
      </div>
    </Dialog>
  );
}
