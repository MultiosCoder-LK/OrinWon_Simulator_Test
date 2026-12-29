import { useEffect, useId, useRef, type ReactNode } from "react";
import { useSubmit } from "../useSubmit";

interface Props {
  title: string;
  action: string;
  /** Runs when the form is sent. The dialog closes if it succeeds. */
  onSubmit: () => Promise<unknown>;
  onClose: () => void;
  wide?: boolean;
  /** Whether the form can be sent. */
  ready?: boolean;
  /** Leaves out Cancel, for a dialog that only shows something. */
  shows?: boolean;
  children: ReactNode;
}

export function Dialog({ title, action, onSubmit, onClose, wide, ready = true, shows, children }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();
  const { busy, error, submit } = useSubmit();

  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);

  return (
    <dialog ref={dialog} className={wide ? "plan-dialog plan-dialog-wide" : "plan-dialog"} aria-labelledby={id} onClose={onClose}>
      <h2 id={id}>{title}</h2>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void submit(async () => {
            await onSubmit();
            dialog.current?.close();
          });
        }}
      >
        {children}
        <p className="error" role="alert">
          {error}
        </p>
        <div className="dialog-actions">
          {!shows && (
            <button type="button" className="button button-quiet" onClick={() => dialog.current?.close()}>
              Cancel
            </button>
          )}
          <button className="button" disabled={busy || !ready}>
            {action}
          </button>
        </div>
      </form>
    </dialog>
  );
}
