import { explain } from "../api";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { FormTable, useTravel } from "./context";
import type { FormRow } from "./types";

export function ApprovalsView() {
  const { path, revision } = useTravel();
  const { data, error } = useLoaded<{ waiting: FormRow[]; done: FormRow[] }>(`${path}/approvals`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head title="Approvals" detail="A manager approves first, then Accounts Payable. Open one to look at it and decide." />
      {data.waiting.length > 0 ? <FormTable rows={data.waiting} withEmployee /> : <p className="empty">Nothing waits for you.</p>}
      {data.done.length > 0 && (
        <section className="plan-card">
          <h3>What you decided lately</h3>
          <FormTable rows={data.done} withEmployee />
        </section>
      )}
    </>
  );
}
