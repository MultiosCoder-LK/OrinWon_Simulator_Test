import { AlertTriangle, Paperclip, X } from "lucide-react";
import { useState } from "react";
import { post, upload } from "../api";
import { useTravel } from "./context";
import type { StoredFile } from "./types";

/** The receipts or quotes in a dialog. They are only sent when `send` is called, after the rest is saved. */
export function useFiles(before: StoredFile[] = []) {
  const { path } = useTravel();
  const [added, setAdded] = useState<File[]>([]);
  const [removed, setRemoved] = useState<number[]>([]);

  async function send(owner: string) {
    for (const one of removed) await post(`${path}/files/${one}/delete`);
    setRemoved([]);
    for (const file of added) {
      await upload(`${path}/${owner}/files`, file, undefined, { name: file.name });
      setAdded((left) => left.filter((one) => one !== file));
    }
  }

  return { kept: before.filter((one) => !removed.includes(one.id)), added, setAdded, removed, setRemoved, send };
}

export function FilesField({ label, hint, files }: { label: string; hint: string; files: ReturnType<typeof useFiles> }) {
  const { path, basics } = useTravel();
  const { kept, added, setAdded, removed, setRemoved } = files;
  const remove = (name: string, onClick: () => void) => (
    <button type="button" className="icon-button" aria-label={`Remove ${name}`} onClick={onClick}>
      <X size={16} aria-hidden />
    </button>
  );
  return (
    <div className="form-row">
      <strong>{label}</strong>
      {(kept.length > 0 || added.length > 0) && (
        <ul className="travel-files">
          {kept.map((one) => (
            <li key={one.id}>
              <Paperclip size={16} aria-hidden />
              <a href={`${path}/files/${one.id}`} download>
                {one.file_name}
              </a>
              {remove(one.file_name, () => setRemoved([...removed, one.id]))}
            </li>
          ))}
          {added.map((file, index) => (
            <li key={`${file.name}${index}`}>
              <Paperclip size={16} aria-hidden />
              <span>{file.name}</span>
              {remove(file.name, () => setAdded(added.filter((one) => one !== file)))}
            </li>
          ))}
        </ul>
      )}
      <input
        type="file"
        multiple
        aria-label={`Add ${label.toLowerCase()}`}
        className="input file-input"
        accept={basics.file_types}
        onChange={(event) => {
          setAdded([...added, ...(event.target.files ?? [])]);
          event.target.value = "";
        }}
      />
      <span className="hint">{hint}</span>
    </div>
  );
}

/** What is attached to a row, and what the approvers should look at. */
export function RowNotes({ files, stops, warnings }: { files: StoredFile[]; stops: string[]; warnings: string[] }) {
  const { path } = useTravel();
  return (
    <>
      {files.map((one) => (
        <a key={one.id} className="travel-receipt" href={`${path}/files/${one.id}`} download>
          <Paperclip size={15} aria-hidden />
          {one.file_name}
        </a>
      ))}
      {[...stops, ...warnings].map((text) => (
        <span key={text} className={stops.includes(text) ? "travel-flag worse" : "travel-flag"}>
          <AlertTriangle size={15} aria-hidden />
          {text}
        </span>
      ))}
    </>
  );
}
