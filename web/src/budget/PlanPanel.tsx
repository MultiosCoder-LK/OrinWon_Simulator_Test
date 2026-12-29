import { useCallback, useState } from "react";
import { ApiError, explain } from "../api";
import { useRights } from "../rights";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import type { PanelProps } from "./BudgetPage";
import { chosenStatement, NameField, Select, StatementSwitch, Switch } from "./Controls";
import { Dialog } from "./Dialog";
import { ExportDialog } from "./ExportDialog";
import { FillDialog } from "./FillDialog";
import { short, signed } from "./format";
import { Grid } from "./Grid";
import { ImportDialog } from "./ImportDialog";
import { STATEMENTS, type Entry, type GridData, type Headline, type Statement, type Version } from "./types";

export function PlanPanel(props: PanelProps) {
  const { path, model, year, revision, send, settings } = props;
  const [open, setOpen] = useState<"import" | "export" | "fill" | "scenario" | "apply" | "delete">();
  const budget = model.versions.find((version) => version.kind === "budget")!;
  const version = model.versions.find((known) => String(known.id) === settings.get("version")) ?? budget;
  const base = model.versions.find((known) => known.id === version.base_id);
  const by = settings.get("by") === "quarter" ? "quarter" : "month";
  const statement = chosenStatement(settings);

  const query = new URLSearchParams({ year: String(year), version: String(version.id), by, statement });
  const { data: grid, error } = useLoaded<GridData>(`${path}/grid?${query}`, revision);

  const mayType = useRights().may("full", "finance/budget-and-forecast/numbers");
  const type = useCallback(
    async (entries: Entry[]) => {
      if (!mayType) throw new ApiError(403, "You can look at these numbers, but not change them.");
      await send("cells", { year, version: version.id, entries });
    },
    [mayType, send, year, version.id],
  );

  return (
    <>
      <div className="plan-bar">
        <StatementSwitch settings={settings} />
        <Select label="Version" value={version.id} onChange={(id) => settings.set({ version: id })}>
          <VersionOptions versions={model.versions} />
        </Select>
        <Select label="Year" value={year} onChange={(chosen) => settings.set({ year: chosen })}>
          {model.years.map((known) => (
            <option key={known.year}>{known.year}</option>
          ))}
        </Select>
        <Switch
          label="Columns"
          value={by}
          options={{ month: "Months", quarter: "Quarters" }}
          onChange={(chosen) => settings.set({ by: chosen })}
        />
        <div className="plan-actions">
          <button data-writes type="button" className="button button-quiet" onClick={() => setOpen("import")}>
            Import
          </button>
          <button type="button" className="button button-quiet" onClick={() => setOpen("export")}>
            Export
          </button>
          {version.kind !== "actual" && (
            <button data-writes type="button" className="button button-quiet" onClick={() => setOpen("fill")}>
              Fill in
            </button>
          )}
          <button data-writes type="button" className="button" onClick={() => setOpen("scenario")}>
            New scenario
          </button>
        </div>
      </div>

      {(model.is_empty || (grid?.is_empty && !base)) && (
        <Welcome whole={model.is_empty} statement={statement} version={version} year={year} send={send} />
      )}
      {base && (
        <div className="scenario-bar">
          <p>
            <strong>{version.name}</strong> is a what-if on the {base.name.toLowerCase()}. What you type here leaves the{" "}
            {base.name.toLowerCase()} as it is.
          </p>
          <button data-writes type="button" className="button button-quiet" onClick={() => setOpen("delete")}>
            Delete
          </button>
          <button data-writes type="button" className="button button-quiet" onClick={() => setOpen("apply")}>
            Apply to {base.name.toLowerCase()}
          </button>
        </div>
      )}

      {error && <p>{explain(error)}</p>}
      {grid && (
        <>
          <Headlines headlines={grid.headlines} reference={grid.reference} year={year} />
          <Grid
            // Other columns or lines start a new selection at the top.
            key={`${by} ${statement}`}
            data={grid}
            model={model}
            scenario={Boolean(base)}
            onType={type}
          />
        </>
      )}

      {open === "import" && <ImportDialog {...props} version={version} onClose={() => setOpen(undefined)} />}
      {open === "export" && <ExportDialog {...props} version={version} onClose={() => setOpen(undefined)} />}
      {open === "fill" && <FillDialog {...props} version={version} onClose={() => setOpen(undefined)} />}
      {open === "scenario" && (
        <ScenarioDialog
          {...props}
          base={base ?? (version.kind === "actual" ? budget : version)}
          onClose={() => setOpen(undefined)}
        />
      )}
      {open === "apply" && base && (
        <Dialog
          title={`Apply ${version.name} to the ${base.name.toLowerCase()}?`}
          action="Apply"
          onSubmit={async () => {
            await send(`scenarios/${version.id}/apply`);
            settings.set({ version: base.id });
          }}
          onClose={() => setOpen(undefined)}
        >
          <p>Its numbers replace the ones in the {base.name.toLowerCase()}, in every year.</p>
        </Dialog>
      )}
      {open === "delete" && base && (
        <Dialog
          title={`Delete ${version.name}?`}
          action="Delete scenario"
          onSubmit={async () => {
            await send(`scenarios/${version.id}/delete`);
            settings.set({ version: base.id });
          }}
          onClose={() => setOpen(undefined)}
        >
          <p>This can't be undone. The {base.name.toLowerCase()} stays as it is.</p>
        </Dialog>
      )}
    </>
  );
}

export function VersionOptions({ versions }: { versions: Version[] }) {
  const scenarios = versions.filter((version) => version.base_id);
  return (
    <>
      {versions
        .filter((version) => !version.base_id)
        .map((version) => (
          <option key={version.id} value={version.id}>
            {version.name}
          </option>
        ))}
      {scenarios.length > 0 && (
        <optgroup label="Scenarios">
          {scenarios.map((version) => (
            <option key={version.id} value={version.id}>
              {version.name}
            </option>
          ))}
        </optgroup>
      )}
    </>
  );
}

interface WelcomeProps extends Pick<PanelProps, "send" | "year"> {
  /** Whether every version is empty, not only this one. */
  whole: boolean;
  statement: Statement;
  version: Version;
}

function Welcome({ whole, statement, version, year, send }: WelcomeProps) {
  const { busy, error, submit } = useSubmit();
  return (
    <div className="welcome">
      <div>
        <h2>{whole ? "The plan is empty" : `The ${STATEMENTS[statement].toLowerCase()} of ${version.name} ${year} has no numbers yet`}</h2>
        <p>
          Click a cell and type, or paste from Excel. Import takes a file{version.kind === "actual" && ", or the actuals from Accounting"}. To see how it works first, add invented numbers that fit
          this setup{whole ? "" : ". Everything else stays as it is"}. Undo takes them out again.
        </p>
        <p className="error" role="alert">
          {error}
        </p>
      </div>
      <button data-writes type="button" className="button" disabled={busy} onClick={() => void submit(() => send("example", { year, version: version.id, statement }))}>
        Add example numbers
      </button>
    </div>
  );
}

function Headlines({ headlines, reference, year }: { headlines: Headline[]; reference: string; year: number }) {
  return (
    <dl className="tiles">
      {headlines.map((headline) => (
        <div key={headline.label} className="tile">
          <dt>
            {headline.label} <span>{year}</span>
          </dt>
          <dd>{short(headline.value, headline.format)}</dd>
          {reference && <Change headline={headline} reference={reference} />}
        </div>
      ))}
    </dl>
  );
}

function Change({ headline, reference }: { headline: Headline; reference: string }) {
  if (headline.value === null || headline.reference === null) return null;
  const change = headline.value - headline.reference;
  const against = `the ${reference.toLowerCase()}`;
  if (Math.abs(change) < (headline.format === "percent" ? 0.0005 : 0.5))
    return <dd className="tile-change">Same as {against}</dd>;
  const points = `${change > 0 ? "+" : "−"}${Math.abs(change * 100).toFixed(1)} points`;
  return (
    <dd className="tile-change">
      <span className={change * headline.good > 0 ? "better" : "worse"}>
        {headline.format === "percent" ? points : signed(change, headline.format)}
      </span>{" "}
      vs {against}
    </dd>
  );
}

function ScenarioDialog({
  model,
  send,
  settings,
  base,
  onClose,
}: PanelProps & { base: Version; onClose: () => void }) {
  const [name, setName] = useState("");
  const [baseId, setBaseId] = useState(base.base_id ?? base.id);
  return (
    <Dialog
      title="New scenario"
      action="Create scenario"
      onSubmit={async () => {
        const { id } = await send<{ id: number }>("scenarios", { name, base: baseId });
        settings.set({ version: id });
      }}
      onClose={onClose}
    >
      <p>
        A scenario starts out the same as the version it's based on. Then change what might turn out differently, such as
        typing +10% on revenue.
      </p>
      <NameField placeholder="Slow second half" value={name} onChange={setName} />
      <Select label="Based on" value={baseId} onChange={(id) => setBaseId(Number(id))}>
        <VersionOptions
          versions={model.versions.filter((version) => version.kind === "budget" || version.kind === "forecast")}
        />
      </Select>
    </Dialog>
  );
}
