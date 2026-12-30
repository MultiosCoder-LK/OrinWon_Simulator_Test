import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { explain, post, type Block, type PageCard, type PageField, type Section } from "./api";
import { Blocks } from "./Blocks";
import { BudgetPage } from "./budget/BudgetPage";
import { FieldInput } from "./FieldInput";
import { LedgerPage } from "./ledger/LedgerPage";
import { Notice } from "./Notice";
import { PayrollPage } from "./payroll/PayrollPage";
import { PopulusPage } from "./populus/PopulusPage";
import { CalculatorPage } from "./calculator/CalculatorPage";
import { ReportsPage } from "./reports/ReportsPage";
import { TravelPage } from "./travel/TravelPage";
import { useLoaded } from "./useLoaded";
import { useTitle } from "./useTitle";

/** Shows a page written in Python: its fields, and the result as they change. */
export function ToolPage({ sections }: { sections: Section[] }) {
  const params = useParams();
  const section = sections.find((candidate) => candidate.slug === params.section);
  const page = section?.pages.find((candidate) => candidate.slug === params.page);
  useTitle(page?.name ?? "");
  if (!section || !page?.ready) return <Notice title="There's no page here" />;

  const path = `/api/sections/${section.slug}/${page.slug}`;
  if (page.screen === "budget") return <BudgetPage section={section} page={page} path={path} />;
  if (page.screen === "ledger") return <LedgerPage section={section} page={page} path={path} />;
  if (page.screen === "time" || page.screen === "payroll") {
    return <PayrollPage key={page.screen} tool={page.screen} section={section} page={page} path={path} />;
  }
  if (page.screen === "calculator") return <CalculatorPage section={section} page={page} path={path} />;
  if (page.screen === "people") return <PopulusPage section={section} page={page} path={path} />;
  if (page.screen === "travel") return <TravelPage section={section} page={page} path={path} />;
  if (page.screen === "reports") return <ReportsPage section={section} page={page} path={path} />;
  return (
    <>
      <p className="crumb">
        <Link to={`/${section.slug}`}>{section.name}</Link>
      </p>
      <h1>{page.name}</h1>
      <p className="lead">{page.summary}</p>
      <Loader key={`${section.slug}/${page.slug}`} path={path} page={page} />
    </>
  );
}

function Loader({ path, page }: { path: string; page: PageCard }) {
  const { data: fields, error } = useLoaded<PageField[]>(path);
  if (error) return <p>{explain(error)}</p>;
  return fields ? <Tool path={path} fields={fields} label={page.name} /> : null;
}

function Tool({ path, fields, label }: { path: string; fields: PageField[]; label: string }) {
  const [typed, setTyped] = useState(() => Object.fromEntries(fields.map((field) => [field.name, field.start])));
  const { blocks, message } = useResult(path, typed);

  return (
    <div className={fields.length ? "tool" : undefined}>
      {fields.length > 0 && (
        <form className="panel" aria-label={label} onSubmit={(event) => event.preventDefault()}>
          {fields.map((field) => (
            <FieldInput
              key={field.name}
              field={field}
              value={typed[field.name] ?? ""}
              onChange={(value) => setTyped((before) => ({ ...before, [field.name]: value }))}
            />
          ))}
          <p className="error" role="alert">
            {message}
          </p>
        </form>
      )}
      <div className={message ? "result result-old" : "result"}>
        <Blocks blocks={blocks} />
      </div>
    </div>
  );
}

const PAUSE_MS = 200;

/** Runs the page shortly after typing stops. The last good result stays up. */
function useResult(path: string, typed: Record<string, string>) {
  const [blocks, setBlocks] = useState<Block[]>([]);
  const [message, setMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      post<Block[]>(path, typed, controller.signal).then(
        (result) => {
          setBlocks(result);
          setMessage("");
        },
        (error: unknown) => !controller.signal.aborted && setMessage(explain(error)),
      );
    }, PAUSE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [path, typed]);

  return { blocks, message };
}
