import { Upload } from "lucide-react";
import { useRef, useState } from "react";
import { explain, get, post, upload } from "../api";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { amount, dollars } from "./amounts";
import { Go, useLedger, useMay, useView } from "./context";
import { period, showDay } from "./days";
import { DayInput, Head } from "./Parts";
import type { ReconcileAccount, ReconcileRow, StatementFile } from "./types";

/** Every account and how far it is reconciled, or one account's reconciliations. */
export function ReconcileView({ account }: { account: string }) {
  return account ? <OneAccount account={account} /> : <Overview />;
}

function Overview() {
  const { path, revision } = useLedger();
  const { data, error } = useLoaded<ReconcileRow[]>(`${path}/reconcile`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head
        title="Reconcile"
        detail="Compare an account with a bank statement or another outside record, and see what is on one side only."
      />
      {data.length === 0 ? (
        <p className="empty">There is nothing to reconcile until an account has transactions.</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">Reconciled through</th>
                <th className="number">Balance</th>
                <th>
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.map((row) => (
                <tr key={row.account}>
                  <td>
                    <Go view="reconcile" params={{ account: row.account }}>
                      {row.name}
                    </Go>
                  </td>
                  <td>{showDay(row.through) || "Never"}</td>
                  <td className="number">{amount(row.balance)}</td>
                  <td className="number">
                    {row.in_progress ? (
                      <Go view="reconciliation" params={{ id: row.in_progress }}>
                        Continue<span className="visually-hidden"> {row.name}</span>
                      </Go>
                    ) : (
                      <Go view="reconcile" params={{ account: row.account }}>
                        Reconcile<span className="visually-hidden"> {row.name}</span>
                      </Go>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function OneAccount({ account }: { account: string }) {
  const may = useMay();
  const { path, revision } = useLedger();
  const { data, error } = useLoaded<ReconcileAccount>(`${path}/reconcile/accounts/${encodeURIComponent(account)}`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <div className="record">
      <Head title={`Reconcile ${data.name}`}>
        <Go view="register" params={{ account: data.account }} className="button button-quiet">
          Account register
        </Go>
        {data.in_progress && (
          <Go view="reconciliation" params={{ id: data.in_progress }} className="button">
            Continue
          </Go>
        )}
      </Head>
      {!data.in_progress && may("full", "reconcile") && <StartForm key={data.next_first} data={data} />}
      {data.past.length > 0 && (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Statement</th>
                <th scope="col">Status</th>
                <th className="number">Statement balance</th>
              </tr>
            </thead>
            <tbody>
              {data.past.map((one) => (
                <tr key={one.id}>
                  <td>
                    <Go view="reconciliation" params={{ id: one.id }}>
                      {showDay(one.first)} to {showDay(one.last)}
                    </Go>
                  </td>
                  <td>
                    <span className={`pill pill-${one.finished ? "paid" : "partial"}`}>
                      {one.finished ? "Reconciled" : "In progress"}
                    </span>
                  </td>
                  <td className="number">{amount(one.closing)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function StartForm({ data }: { data: ReconcileAccount }) {
  const { path, basics, reload } = useLedger();
  const view = useView();
  const lastMonth = period("last-month", basics.today, 1);
  const [first, setFirst] = useState(data.next_first ?? lastMonth.first);
  const [last, setLast] = useState(data.next_first ? period("month", data.next_first, 1).last : lastMonth.last);
  const [closing, setClosing] = useState("");
  const [file, setFile] = useState<StatementFile & { name: string }>();
  const [turned, setTurned] = useState(false);
  const { busy, error, submit } = useSubmit();
  const picker = useRef<HTMLInputElement>(null);
  const base = `${path}/reconcile/accounts/${data.account}`;
  const before = useLoaded<{ opening: number }>(`${base}/opening?first=${first}`);
  const opening = data.opening ?? before.data?.opening;

  const lines = (file?.lines ?? []).map((line) => (turned ? { ...line, amount: -line.amount } : line));
  const inside = lines.filter((line) => first <= line.day && line.day <= last);
  const outside = lines.length - inside.length;

  async function read(chosen: File) {
    const found = await upload<StatementFile>(`${base}/read`, chosen);
    const days = found.lines.map((line) => line.day).sort();
    if (!data.next_first) setFirst(period("month", days[0]!, 1).first);
    setLast(period("month", days.at(-1)!, 1).last);
    setTurned(found.turned);
    setFile({ ...found, name: chosen.name });
  }

  async function makeUp() {
    const made = await get<{ lines: StatementFile["lines"]; closing: number }>(
      `${base}/example?${new URLSearchParams({ first, last })}`,
    );
    setFile({ lines: made.lines, unread: [], unread_count: 0, turned: false, name: "Made-up statement" });
    setTurned(false);
    setClosing(made.closing.toFixed(2));
  }

  async function start() {
    const { id } = await post<{ id: number }>(`${path}/reconciliations`, {
      account: data.account,
      first,
      last,
      closing,
      lines: inside,
    });
    reload();
    view.go("reconciliation", { id });
  }

  return (
    <form
      className="plan-card"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(start);
      }}
    >
      <h3>{data.next_first ? "Next statement" : "First statement"}</h3>
      <p className="hint">
        Choose the statement as an Excel or CSV file, which most banks offer as a download. Without a file, you tick off what
        you see on the statement.
      </p>
      <div className="view-actions start-file">
        <input
          ref={picker}
          type="file"
          hidden
          accept=".xlsx,.csv,.txt"
          onChange={(event) => {
            const chosen = event.target.files?.[0];
            event.target.value = "";
            if (chosen) void submit(() => read(chosen));
          }}
        />
        <button type="button" className="button button-quiet with-icon" disabled={busy} onClick={() => picker.current?.click()}>
          <Upload size={18} aria-hidden />
          {file ? "Choose another file" : "Choose a statement file"}
        </button>
        {file && (
          <button type="button" className="text-button" onClick={() => setFile(undefined)}>
            Go on without a file
          </button>
        )}
        {!file && basics.has_example && (
          <button type="button" className="text-button" disabled={busy} onClick={() => void submit(makeUp)}>
            Try with a made-up statement
          </button>
        )}
      </div>
      {file && (
        <div className="scenario-bar file-read" role="status">
          <p>
            <strong>{file.name}</strong>: {inside.length} {inside.length === 1 ? "line" : "lines"} in these dates
            {outside > 0 && `, and ${outside} outside them that will be left out`}.
          </p>
          {file.unread_count > 0 && (
            <p>
              {file.unread_count} {file.unread_count === 1 ? "row has" : "rows have"} no date or amount that can be read:{" "}
              {file.unread.join(", ")}
              {file.unread_count > file.unread.length && " and others"}.
            </p>
          )}
          <label className="check">
            <input type="checkbox" checked={turned} onChange={(event) => setTurned(event.target.checked)} />
            Turn plus and minus around, for a file that counts the other way than your ledger
          </label>
        </div>
      )}
      <div className="plan-bar">
        {data.next_first ? (
          <div className="pick">
            <span className="pick-label">First day</span>
            <span className="fixed">{showDay(first)}</span>
          </div>
        ) : (
          <DayInput label="First day" value={first} onChange={(day) => day && setFirst(day)} />
        )}
        <DayInput label="Last day" value={last} onChange={(day) => day && setLast(day)} />
        <label className="pick">
          <span className="pick-label">Balance the statement ends with</span>
          <input
            className="input"
            inputMode="decimal"
            autoComplete="off"
            required
            maxLength={40}
            value={closing}
            onChange={(event) => setClosing(event.target.value)}
          />
        </label>
      </div>
      <p className="hint">
        {opening !== undefined && (
          <>
            It starts from <strong>{dollars(opening)}</strong>,{" "}
            {data.next_first ? "where the last one ended." : "the balance in your ledger before the first day."}{" "}
          </>
        )}
        {!data.next_first && "Everything before that day is taken as already reconciled."}
      </p>
      <p className="error" role="alert">
        {error}
      </p>
      <div>
        <button className="button" disabled={busy}>
          Compare
        </button>
      </div>
    </form>
  );
}
