import { useState } from "react";
import { post } from "../api";
import { NameField } from "./Controls";
import { Dialog } from "./Dialog";
import type { Plans } from "./types";

interface Props {
  root: string;
  list: Plans;
  onAdded: (id: number) => void;
  onClose: () => void;
}

/** Starts a plan from a template, or from the setup of a plan that is there already. */
export function NewPlanDialog({ root, list, onAdded, onClose }: Props) {
  const [name, setName] = useState("");
  const [start, setStart] = useState(`template ${list.templates[0]!.key}`);
  const [kind, from] = start.split(" ");

  const option = (value: string, title: string, summary?: string) => (
    <label key={value} className="start">
      <input type="radio" name="start" checked={start === value} onChange={() => setStart(value)} />
      <span>
        <strong>{title}</strong>
        {summary && <span className="hint">{summary}</span>}
      </span>
    </label>
  );

  return (
    <Dialog
      title="New plan"
      action="Create plan"
      wide
      onSubmit={async () => {
        const body = kind === "copy" ? { name, copy_of: Number(from) } : { name, template: from };
        onAdded((await post<{ id: number }>(`${root}/plans`, body)).id);
      }}
      onClose={onClose}
    >
      <NameField placeholder="Side business 2027" value={name} onChange={setName} />
      <fieldset className="starts">
        <legend>Start from a template</legend>
        {list.templates.map((template) => option(`template ${template.key}`, template.name, template.summary))}
      </fieldset>
      <fieldset className="starts">
        <legend>Or copy the setup of a plan, without its numbers</legend>
        {list.plans.map((plan) => option(`copy ${plan.id}`, plan.name))}
      </fieldset>
      <p className="hint">You can change the accounts and formulas afterwards. Other plans stay as they are.</p>
    </Dialog>
  );
}
