import { useEffect, useState, type ReactNode } from "react";
import { explain, post, upload } from "../api";
import { useSubmit } from "../useSubmit";
import { AccountingDialog } from "./AccountingDialog";
import type { PanelProps } from "./BudgetPage";
import { Select, Switch } from "./Controls";
import { Dialog } from "./Dialog";
import { cell, count } from "./format";
import { VersionOptions } from "./PlanPanel";
import { MONTHS, STATEMENTS, type Account, type FileSheet, type ImportReport, type Statement, type Version } from "./types";

type Choices = Record<string, string>;

type Source = "file" | "accounting";
const SOURCES: Record<Source, string> = { file: "Excel or CSV file", accounting: "Accounting" };

/** Imports from a file or from the Accounting section. */
export function ImportDialog(props: PanelProps & { version: Version; onClose: () => void }) {
  const [source, setSource] = useState<Source>(props.version.kind === "actual" ? "accounting" : "file");
  const choice = <Switch label="Import from" value={source} options={SOURCES} onChange={setSource} />;
  return source === "file" ? (
    <FileDialog {...props}>{choice}</FileDialog>
  ) : (
    <AccountingDialog {...props}>{choice}</AccountingDialog>
  );
}

/** Puts the accounts and amounts of an Excel or CSV file into the plan, after showing what will happen. */
function FileDialog({
  path,
  model,
  year: shownYear,
  send,
  settings,
  version: shownVersion,
  onClose,
  children,
}: PanelProps & { version: Version; onClose: () => void; children: ReactNode }) {
  const [version, setVersion] = useState(shownVersion.id);
  const [year, setYear] = useState(shownYear);
  const [sheets, setSheets] = useState<FileSheet[]>();
  const [choices, setChoices] = useState<Choices>({});
  const [checked, setChecked] = useState<{ form: object; report?: ImportReport; problem?: string }>();
  const reading = useSubmit();
  const [form, setForm] = useState<object>();

  // Every choice is tried out on the server, which says what would happen without saving anything.
  useEffect(() => {
    if (!sheets) return;
    const next = { version, year, sheets, choices };
    setForm(next);
    const controller = new AbortController();
    post<ImportReport>(`${path}/import`, { ...next, check: true }, controller.signal).then(
      (report) => setChecked({ form: next, report }),
      (error: unknown) => !controller.signal.aborted && setChecked({ form: next, problem: explain(error) }),
    );
    return () => controller.abort();
  }, [path, version, year, sheets, choices]);

  function choose(file: File | undefined) {
    if (!file) return;
    setSheets(undefined);
    setChecked(undefined);
    void reading.submit(async () => {
      const found = await upload<FileSheet[]>(`${path}/import/read`, file);
      const start: Choices = {};
      found.forEach((sheet, s) =>
        sheet.rows.forEach((row, r) => {
          if (row.account === null) start[`${s}.${r}`] = row.choice;
        }),
      );
      setChoices(start);
      setSheets(found);
    });
  }

  const hasYears = sheets?.every((sheet) => sheet.columns.every((column) => column.year !== null));
  return (
    <Dialog
      title="Import from Excel or CSV"
      action="Import"
      wide
      ready={Boolean(checked?.report) && checked?.form === form}
      onSubmit={async () => {
        const report = await send<ImportReport>("import", { ...form, check: false });
        settings.set({ version, year: report.years.includes(year) ? year : (report.years[0] ?? year) });
      }}
      onClose={onClose}
    >
      {children}
      <p>
        The top row needs months, quarters or years, and the first column the account names, like a statement. To get a
        file to fill in, export this plan first.
      </p>
      <div className="form-row">
        <label htmlFor="import-file">File</label>
        <input
          id="import-file"
          className="input file-input"
          type="file"
          accept=".xlsx,.xlsm,.csv,.txt"
          autoFocus
          onChange={(event) => choose(event.target.files?.[0])}
        />
        <p className="error" role="alert">
          {reading.error}
        </p>
      </div>
      <div className="pair">
        <Select label="Into" value={version} onChange={(id) => setVersion(Number(id))}>
          <VersionOptions versions={model.versions} />
        </Select>
        {!hasYears && (
          <Select label="Year" value={year} onChange={(chosen) => setYear(Number(chosen))}>
            {model.years.map((known) => (
              <option key={known.year}>{known.year}</option>
            ))}
          </Select>
        )}
      </div>
      {sheets && (
        <NewLines
          sheets={sheets}
          accounts={model.accounts}
          canAdd={model.can_set_up}
          choices={choices}
          onChoose={(key, choice) => setChoices((before) => ({ ...before, [key]: choice }))}
        />
      )}
      {sheets && (
        <div className="import-result" aria-live="polite">
          {!checked && <p>Checking the file…</p>}
          {checked?.problem && <p className="worse">{checked.problem}</p>}
          {checked?.report && <Report report={checked.report} sheets={sheets} />}
        </div>
      )}
    </Dialog>
  );
}

interface NewLinesProps {
  sheets: FileSheet[];
  accounts: Account[];
  canAdd: boolean;
  choices: Choices;
  onChoose: (key: string, choice: string) => void;
}

/** The lines of the file that the plan has no account for, each with what to do with it. */
function NewLines({ sheets, accounts, canAdd, choices, onChoose }: NewLinesProps) {
  const lines = sheets.flatMap((sheet, s) =>
    sheet.rows.flatMap((row, r) =>
      row.account === null && (row.has_numbers || row.choice !== "skip") ? [{ sheet, s, row, r, key: `${s}.${r}` }] : [],
    ),
  );
  if (!lines.length) return null;
  const parents = accounts.filter(
    (account) => account.format === "money" && !account.month_rule && !account.total_rule && account.carries_from === null,
  );
  return (
    <section>
      <h3>Lines that aren't in this plan</h3>
      {!canAdd && <p className="hint">Only admins can add accounts. You can put a line into one that is there.</p>}
      <ul className="item-list new-lines">
        {lines.map(({ sheet, s, row, r, key }) => {
          // Other new lines that have lines below them in the file.
          const above = sheet.rows.flatMap((other, index) =>
            index < r && /^(add|row):/.test(choices[`${s}.${index}`] ?? "") && sheet.rows.some((child) => child.parent === index)
              ? [{ index, name: other.name }]
              : [],
          );
          return (
            <li key={key}>
              <span>{row.name}</span>
              <select
                className="input"
                aria-label={`What to do with ${row.name}`}
                value={choices[key]}
                onChange={(event) => onChoose(key, event.target.value)}
              >
                <option value="skip">Skip it</option>
                {canAdd && (
                  <optgroup label="Add an account">
                    <option value="add:">New, on its own</option>
                    {above.map(({ index, name }) => (
                      <option key={index} value={`row:${index}`}>
                        New, part of {name} (new)
                      </option>
                    ))}
                    {parents.map((account) => (
                      <option key={account.id} value={`add:${account.id}`}>
                        New, part of {account.name}
                      </option>
                    ))}
                  </optgroup>
                )}
                {(Object.keys(STATEMENTS) as Statement[]).map((statement) => (
                  <optgroup key={statement} label={`Put into an account: ${STATEMENTS[statement].toLowerCase()}`}>
                    {accounts
                      .filter((account) => account.statement === statement)
                      .map((account) => (
                        <option key={account.id} value={`use:${account.id}`}>
                          Same as {account.name}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Report({ report, sheets }: { report: ImportReport; sheets: FileSheet[] }) {
  const ignored = sheets.flatMap((sheet) => sheet.ignored);
  const unreadable = sheets.flatMap((sheet) => sheet.unreadable);
  const notes = [
    report.added.length > 0 && `New accounts: ${report.added.join(", ")}. Undo doesn't remove these.`,
    report.turned && "Costs are negative in this file. They're turned into positive numbers, as this plan subtracts them.",
    report.closed > 0 && `${count(report.closed, "amount is", "amounts are")} left out, because those months are closed.`,
    report.skipped.length > 0 && `Skipped: ${report.skipped.join(", ")}.`,
    report.repeated.length > 0 && `In the file more than once, so only the first one counts: ${report.repeated.join(", ")}.`,
    ignored.length > 0 && `Columns that aren't a month, quarter or year: ${ignored.join(", ")}.`,
    unreadable.length > 0 && `Not a number, so left out: ${unreadable.join("; ")}.`,
  ].filter(Boolean);
  return (
    <>
      <p>
        <strong>
          {report.cells
            ? `Fills in ${count(report.cells, "amount", "amounts")} on ${count(report.lines, "line", "lines")}, in ${report.years.join(", ")}.`
            : "Adds accounts, but changes no amounts."}
        </strong>{" "}
        Blank cells leave the plan as it is.
      </p>
      {notes.length > 0 && (
        <ul>
          {notes.map((note) => (
            <li key={String(note)}>{note}</li>
          ))}
        </ul>
      )}
      {report.differences.length > 0 && (
        <details>
          <summary>
            {count(
              report.differences.length + report.more_differences,
              "total or formula comes out",
              "totals and formulas come out",
            )}{" "}
            different from the file
          </summary>
          <p className="hint">These aren't imported, because the plan works them out itself.</p>
          <table>
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">In the file</th>
                <th scope="col">In the plan</th>
              </tr>
            </thead>
            <tbody>
              {report.differences.map((line) => (
                <tr key={`${line.name} ${line.year} ${line.months.join()}`}>
                  <td>
                    {line.name}, {period(line.months)} {line.year}
                  </td>
                  <td>{cell(line.file, line.format)}</td>
                  <td>{cell(line.plan, line.format)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {report.more_differences > 0 && <p className="hint">And {report.more_differences} more.</p>}
        </details>
      )}
    </>
  );
}

function period(months: number[]): string {
  if (months.length === 12) return "all of";
  const first = MONTHS[months[0]! - 1];
  return months.length === 1 ? first! : `${first} to ${MONTHS[months.at(-1)! - 1]}`;
}
