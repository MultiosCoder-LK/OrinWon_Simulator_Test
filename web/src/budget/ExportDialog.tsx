import { useState } from "react";
import { download } from "../demo/server";
import type { PanelProps } from "./BudgetPage";
import { chosenStatement } from "./Controls";
import { Dialog } from "./Dialog";
import { STATEMENTS, type Version } from "./types";

/** Downloads the version and year on screen. */
export function ExportDialog({
  path,
  year,
  settings,
  version,
  onClose,
}: PanelProps & { version: Version; onClose: () => void }) {
  const [format, setFormat] = useState("xlsx");
  const statement = chosenStatement(settings);
  const formats = {
    xlsx: ["Excel", "Both statements, each on its own sheet"],
    csv: ["CSV", `The ${STATEMENTS[statement].toLowerCase()} only`],
  };

  return (
    <Dialog
      title={`Export ${version.name} ${year}`}
      action="Export"
      onSubmit={async () => {
        const query = new URLSearchParams({ year: String(year), version: String(version.id), format, statement });
        await download(`${path}/export?${query}`);
      }}
      onClose={onClose}
    >
      <fieldset className="starts">
        <legend>File</legend>
        {Object.entries(formats).map(([key, [title, summary]]) => (
          <label key={key} className="start">
            <input type="radio" name="format" checked={format === key} onChange={() => setFormat(key)} />
            <span>
              <strong>{title}</strong>
              <span className="hint">{summary}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <p className="hint">You can change the numbers in the file and import it again.</p>
    </Dialog>
  );
}
