import { useState } from "react";
import { explain } from "./api";

/** Runs a form's action, keeping track of whether it is busy or failed. */
export function useSubmit() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(action: () => Promise<unknown>): Promise<void> {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (problem) {
      setError(explain(problem));
    } finally {
      setBusy(false);
    }
  }

  return { busy, error, submit };
}
