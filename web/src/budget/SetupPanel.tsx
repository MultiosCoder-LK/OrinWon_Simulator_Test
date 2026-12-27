import { useState } from "react";
import { post } from "../api";
import { useSubmit } from "../useSubmit";
import type { PanelProps } from "./BudgetPage";
import { NameField, Select, TreeOptions } from "./Controls";
import { Dialog } from "./Dialog";
import { MONTHS, STATEMENTS, type Account, type Format, type PlanInfo, type Plans, type Statement } from "./types";

type Open =
  | { kind: "account"; account?: Account; statement: Statement }
  | { kind: "delete"; account: Account }
  | { kind: "clear" }
  | { kind: "rename" }
  | { kind: "delete-plan" };

interface SetupProps extends PanelProps {
  plan: PlanInfo;
  list: Plans;
  onRenamed: () => void;
  onDeleted: () => void;
}

/** The plan itself, its accounts, and which months are closed. */
export function SetupPanel({ path, model, year, send, settings, plan, list, onRenamed, onDeleted }: SetupProps) {
  const [open, setOpen] = useState<Open>();
  const { busy, error, submit } = useSubmit();
  const closed = model.years.find((known) => known.year === year)?.closed_months ?? 0;
  const close = () => setOpen(undefined);
  const canSetUp = model.can_set_up;
  const template = list.templates.find((known) => known.key === plan.template);

  return (
    <>
      {!canSetUp && <p className="scenario-bar">Only admins can change the setup.</p>}
      <section className="plan-card">
        <header className="card-head">
          <h2>{plan.name}</h2>
          {canSetUp && (
            <span className="item-actions">
              <button type="button" className="text-button" onClick={() => setOpen({ kind: "rename" })}>
                Rename
              </button>
              {list.plans.length > 1 && (
                <button type="button" className="text-button" onClick={() => setOpen({ kind: "delete-plan" })}>
                  Delete
                </button>
              )}
            </span>
          )}
        </header>
        <p className="hint">
          {template && `Started from the ${template.name} template. `}
          The setup on this page is for this plan only.
        </p>
      </section>

      <fieldset className="plan-card" disabled={!canSetUp || busy}>
        <h2>Closed months</h2>
        <p className="hint">Once a month's actuals are final, close it. The forecast then uses the actuals for it.</p>
        <div className="plan-bar">
          <Select label="Year" value={year} onChange={(chosen) => settings.set({ year: chosen })}>
            {model.years.map((known) => (
              <option key={known.year}>{known.year}</option>
            ))}
          </Select>
          <Select
            label="Closed"
            value={closed}
            onChange={(months) => void submit(() => send("closed-months", { year, months: Number(months) }))}
          >
            <option value={0}>None yet</option>
            {MONTHS.map((month, index) => (
              <option key={month} value={index + 1}>
                {index === 0 ? month : `Jan to ${month}`}
              </option>
            ))}
          </Select>
        </div>
        <p className="error" role="alert">
          {error}
        </p>
      </fieldset>

      {(Object.keys(STATEMENTS) as Statement[]).map((statement) => (
        <AccountList
          key={statement}
          title={STATEMENTS[statement]}
          accounts={model.accounts.filter((account) => account.statement === statement)}
          all={model.accounts}
          canSetUp={canSetUp}
          onAdd={() => setOpen({ kind: "account", statement })}
          onEdit={(account) => setOpen({ kind: "account", account, statement })}
          onDelete={(account) => setOpen({ kind: "delete", account })}
        />
      ))}
      {canSetUp && !model.is_empty && (
        <button type="button" className="button button-quiet" onClick={() => setOpen({ kind: "clear" })}>
          Remove all numbers
        </button>
      )}

      {open?.kind === "account" && (
        <AccountDialog account={open.account} statement={open.statement} accounts={model.accounts} send={send} onClose={close} />
      )}
      {open?.kind === "delete" && (
        <Dialog
          title={`Delete ${open.account.name}?`}
          action="Delete"
          onSubmit={() => send(`accounts/${open.account.id}/delete`)}
          onClose={close}
        >
          <p>Its numbers are deleted too, in every version and year. This can't be undone.</p>
        </Dialog>
      )}
      {open?.kind === "rename" && <RenameDialog plan={plan} send={send} onRenamed={onRenamed} onClose={close} />}
      {open?.kind === "delete-plan" && (
        <Dialog
          title={`Delete ${plan.name}?`}
          action="Delete plan"
          onSubmit={async () => {
            await post(`${path}/delete`);
            onDeleted();
          }}
          onClose={close}
        >
          <p>
            Its accounts, formulas, scenarios and numbers for every year are deleted too. This can't be undone. Your
            other plans stay as they are.
          </p>
        </Dialog>
      )}
      {open?.kind === "clear" && (
        <Dialog title="Remove all numbers?" action="Remove numbers" onSubmit={() => send("clear")} onClose={close}>
          <p>
            This empties every version, scenario and year, and opens all closed months. The accounts stay.
            Undo brings the numbers back, but not the closed months.
          </p>
        </Dialog>
      )}
    </>
  );
}

interface RenameProps extends Pick<SetupProps, "plan" | "send" | "onRenamed"> {
  onClose: () => void;
}

function RenameDialog({ plan, send, onRenamed, onClose }: RenameProps) {
  const [name, setName] = useState(plan.name);
  return (
    <Dialog
      title={`Rename ${plan.name}`}
      action="Save"
      onSubmit={async () => {
        await send("rename", { name });
        onRenamed();
      }}
      onClose={onClose}
    >
      <NameField value={name} onChange={setName} />
    </Dialog>
  );
}

function ruleNote(account: Account, all: Account[]): string {
  if (account.carries_from !== null) {
    return `Carried over from ${all.find((known) => known.id === account.carries_from)?.name}, a month earlier`;
  }
  if (account.month_rule) return `= ${account.month_rule}`;
  if (account.total_rule) return `Typed in. Totals = ${account.total_rule}`;
  return "";
}

interface AccountListProps {
  title: string;
  accounts: Account[];
  /** The accounts of both statements. */
  all: Account[];
  canSetUp: boolean;
  onAdd: () => void;
  onEdit: (account: Account) => void;
  onDelete: (account: Account) => void;
}

function AccountList({ title, accounts, all, canSetUp, onAdd, onEdit, onDelete }: AccountListProps) {
  return (
    <section className="plan-card">
      <header className="card-head">
        <h2>{title} accounts</h2>
        {canSetUp && (
          <button type="button" className="button button-quiet" onClick={onAdd} aria-label={`Add to the ${title.toLowerCase()}`}>
            Add
          </button>
        )}
      </header>
      <ul className="item-list">
        {accounts.map((account) => (
          <li key={account.id} className={account.is_total ? "total" : undefined}>
            <span style={{ paddingLeft: account.depth * 20 }}>
              {account.weight === -1 && account.parent_id !== null && (
                <span className="minus" title="Subtracts from the total above">
                  −<span className="visually-hidden">Subtracts:</span>
                </span>
              )}
              {account.name}
            </span>
            <span className="hint">{ruleNote(account, all)}</span>
            {canSetUp && (
              <span className="item-actions">
                <button
                  type="button"
                  className="text-button"
                  aria-label={`Edit ${account.name}`}
                  onClick={() => onEdit(account)}
                >
                  Edit
                </button>
                {!account.is_total && (
                  <button
                    type="button"
                    className="text-button"
                    aria-label={`Delete ${account.name}`}
                    onClick={() => onDelete(account)}
                  >
                    Delete
                  </button>
                )}
              </span>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** How an account gets its numbers. Each is a mix of a rule for months and a rule for totals. */
const SOURCES = {
  typed: "Typed in, and added up",
  monthly: "A formula each month, then added up",
  ratio: "A formula everywhere, such as a margin",
  rate: "Typed in, with a formula for totals, such as a tax rate",
  carried: "Carried over from a month earlier, such as cash",
};
type Source = keyof typeof SOURCES;

function sourceOf(account?: Account): Source {
  if (account && account.carries_from !== null) return "carried";
  if (account?.month_rule) return account.total_rule ? "ratio" : "monthly";
  return account?.total_rule ? "rate" : "typed";
}

interface AccountDialogProps extends Pick<PanelProps, "send"> {
  account: Account | undefined;
  statement: Statement;
  accounts: Account[];
  onClose: () => void;
}

function AccountDialog({ account, statement: start, accounts, send, onClose }: AccountDialogProps) {
  const [name, setName] = useState(account?.name ?? "");
  const [parent, setParent] = useState(String(account?.parent_id ?? ""));
  const [weight, setWeight] = useState(String(account?.weight ?? 1));
  const [format, setFormat] = useState<Format>(account?.format ?? "money");
  const [source, setSource] = useState<Source>(sourceOf(account));
  const [formula, setFormula] = useState(account?.month_rule || account?.total_rule || "");
  const [statement, setStatement] = useState(start);
  const [carries, setCarries] = useState(String(account?.carries_from ?? ""));
  const [headline, setHeadline] = useState(account?.headline ?? false);

  return (
    <Dialog
      title={account ? `Edit ${account.name}` : "Add an account"}
      action="Save"
      ready={source !== "carried" || carries !== ""}
      onSubmit={() =>
        send(account ? `accounts/${account.id}` : "accounts", {
          name,
          parent_id: parent ? Number(parent) : null,
          weight: Number(weight),
          format,
          month_rule: source === "monthly" || source === "ratio" ? formula : "",
          total_rule: source === "rate" || source === "ratio" ? formula : "",
          headline,
          statement,
          carries_from: source === "carried" && carries ? Number(carries) : null,
        })
      }
      onClose={onClose}
    >
      <NameField value={name} onChange={setName} />
      <div className="pair">
        <Select label="Part of" value={parent} onChange={setParent}>
          <option value="">Nothing</option>
          <TreeOptions
            items={accounts.filter(
              (known) => known.statement === statement && known.id !== account?.id && known.format !== "percent",
            )}
          />
        </Select>
        {parent && (
          <Select label="It" value={weight} onChange={setWeight}>
            <option value="1">Adds to it</option>
            <option value="-1">Subtracts from it</option>
          </Select>
        )}
      </div>
      {!parent && (
        <Select label="Statement" value={statement} onChange={(value) => setStatement(value as Statement)}>
          {(Object.keys(STATEMENTS) as Statement[]).map((key) => (
            <option key={key} value={key}>
              {STATEMENTS[key]}
            </option>
          ))}
        </Select>
      )}
      <Select label="Shown as" value={format} onChange={(value) => setFormat(value as Format)}>
        <option value="money">Money</option>
        <option value="number">Number</option>
        <option value="percent">Percentage</option>
      </Select>
      {!account?.is_total && (
        <Select label="Numbers come from" value={source} onChange={(value) => setSource(value as Source)}>
          {(Object.keys(SOURCES) as Source[]).map((key) => (
            <option key={key} value={key}>
              {SOURCES[key]}
            </option>
          ))}
        </Select>
      )}
      {source === "carried" && (
        <Select label="Each month starts with last month's" value={carries} onChange={setCarries}>
          <option value="">Choose an account</option>
          <TreeOptions items={accounts.filter((known) => known.id !== account?.id)} />
        </Select>
      )}
      {source !== "typed" && source !== "carried" && (
        <div className="form-row">
          <label htmlFor="account-formula">Formula</label>
          <input
            id="account-formula"
            className="input"
            placeholder="[Salaries] * [Payroll tax rate]"
            aria-describedby="formula-hint"
            autoComplete="off"
            maxLength={500}
            required
            value={formula}
            onChange={(event) => setFormula(event.target.value)}
          />
          <p id="formula-hint" className="hint">
            Put account names in square brackets, with + - * / and ( ).
          </p>
        </div>
      )}
      <label className="check">
        <input type="checkbox" checked={headline} onChange={(event) => setHeadline(event.target.checked)} />
        Show it above the plan
      </label>
    </Dialog>
  );
}
