import { Download } from "lucide-react";
import { useState } from "react";
import { post, upload } from "../api";
import { Dialog } from "../budget/Dialog";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { usePay } from "../payroll/context";
import { Check, Field, Pick, stamp } from "../payroll/Parts";
import { useChoices } from "./PopulusPage";
import type { Paper, Person } from "./types";

function sizeOf(bytes: number): string {
  return bytes < 1_000_000 ? `${Math.max(1, Math.round(bytes / 1000))} KB` : `${(bytes / 1_000_000).toFixed(1)} MB`;
}

/** Tax forms and other files, which download exactly as they were uploaded. */
export function Documents({ person, own }: { person: Person; own: boolean }) {
  const { path } = usePay();
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState<Paper>();
  const base = own ? `${path}/mine/documents` : `${path}/people/${person.id}/documents`;
  const groups: [string, Paper[]][] = [
    ["Tax forms", person.documents.filter((row) => row.is_tax)],
    ["Other documents", person.documents.filter((row) => !row.is_tax)],
  ];
  return (
    <>
      <Head
        title={own ? "My tax forms and documents" : "Tax forms and documents"}
        detail={
          own
            ? "Hand in a signed form here. An admin enters what it says into payroll."
            : "Kept encrypted. Each download is noted in the history. What a tax form says is entered in Payroll."
        }
      >
        <button data-writes type="button" className="button" onClick={() => setAdding(true)}>
          Upload
        </button>
      </Head>
      {groups.map(
        ([title, rows]) =>
          (rows.length > 0 || title === "Tax forms") && (
            <section key={title}>
              <h3>{title}</h3>
              {rows.length === 0 ? (
                <p className="empty">No tax forms yet.</p>
              ) : (
                <div className="table-frame list">
                  <table>
                    <thead>
                      <tr>
                        <th scope="col">Document</th>
                        <th scope="col">Signed</th>
                        <th scope="col">Uploaded</th>
                        {!own && <th scope="col">Seen by</th>}
                        <th scope="col" />
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((row) => (
                        <tr key={row.id}>
                          <td className="about">
                            {row.name}
                            <span className="hint">
                              {row.file_name}, {sizeOf(row.size)}
                            </span>
                          </td>
                          <td>{showDay(row.signed)}</td>
                          <td>
                            {stamp(row.at)}
                            {!own && <div className="hint">{row.who}</div>}
                          </td>
                          {!own && <td>{row.shared ? "Them and admins" : "Admins only"}</td>}
                          <td>
                            <div className="item-actions">
                              <a href={`${base}/${row.id}/file`} download className="with-icon">
                                <Download size={16} aria-hidden />
                                Download
                              </a>
                              {!own && (
                                <button data-writes type="button" className="text-button" onClick={() => setDeleting(row)}>
                                  Delete
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          ),
      )}
      {adding && <UploadDialog to={base} own={own} onClose={() => setAdding(false)} />}
      {deleting && <DeleteDialog from={base} paper={deleting} onClose={() => setDeleting(undefined)} />}
    </>
  );
}

function UploadDialog({ to, own, onClose }: { to: string; own: boolean; onClose: () => void }) {
  const { reload } = usePay();
  const { documents, file_types } = useChoices();
  const offered = documents.filter((row) => row.is_tax || !own);
  const [typed, setTyped] = useState({ kind: offered[0]!.kind, signed: "", shared: true });
  const [file, setFile] = useState<File>();
  const change = (changes: Partial<typeof typed>) => setTyped({ ...typed, ...changes });
  return (
    <Dialog
      title="Upload a document"
      action="Upload"
      ready={file !== undefined}
      onSubmit={() => upload(to, file!, undefined, { ...typed, signed: typed.signed || null, name: file!.name }).then(reload)}
      onClose={onClose}
    >
      <Pick
        label="Kind of document"
        value={typed.kind}
        // Reviews and the like are for admins only, unless someone decides otherwise.
        onChange={(kind) => change({ kind, shared: offered.find((row) => row.kind === kind)!.is_tax })}
      >
        {offered.map((row) => (
          <option key={row.kind} value={row.kind}>
            {row.name}
          </option>
        ))}
      </Pick>
      <label className="form-row">
        <strong>File</strong>
        <input type="file" className="input file-input" accept={file_types} required onChange={(event) => setFile(event.target.files?.[0])} />
        <span className="hint">A PDF, picture, Word, Excel or text file of up to 10 MB. It downloads later exactly as it is.</span>
      </label>
      <Field label="Signed on" type="date" value={typed.signed} onChange={(signed) => change({ signed })} />
      {!own && <Check label="The employee can see and download it" checked={typed.shared} onChange={(shared) => change({ shared })} />}
    </Dialog>
  );
}

function DeleteDialog({ from, paper, onClose }: { from: string; paper: Paper; onClose: () => void }) {
  const { reload } = usePay();
  const [reason, setReason] = useState("");
  return (
    <Dialog
      title={`Delete ${paper.file_name}?`}
      action="Delete for good"
      onSubmit={() => post(`${from}/${paper.id}/delete`, { reason }).then(reload)}
      onClose={onClose}
    >
      <p>
        The file can't be brought back. The IRS asks employers to keep each Form W-4 for at least four years, so upload a new one next to the
        old one instead of replacing it.
      </p>
      <Field label="Reason" required placeholder="Uploaded to the wrong person" value={reason} onChange={setReason} />
    </Dialog>
  );
}
