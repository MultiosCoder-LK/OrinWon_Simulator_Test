import { useState, type ReactNode } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount, dollars } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { Go, usePay } from "../payroll/context";
import { payOf } from "../payroll/EmployeesView";
import { Enrollments, EnrollmentTable } from "../payroll/Enrollments";
import { AdjustDialog, Histories, inYears } from "../payroll/LeaveView";
import { CheckTable } from "../payroll/MineView";
import { NumbersButton, useNumbers } from "../payroll/Numbers";
import { Ask, clock, Field, hours, Pick, span, stamp } from "../payroll/Parts";
import { useLoaded } from "../useLoaded";
import { Avatar } from "./ChartView";
import { Documents } from "./Documents";
import { EndDialog, JobDialog, PayDialog, PersonalDialog } from "./forms";
import { useChoices } from "./PopulusPage";
import type { Happening, Person } from "./types";

const TABS = {
  summary: "Summary",
  job: "Job and pay",
  personal: "Personal",
  time: "Time and leave",
  pay: "Pay and benefits",
  documents: "Tax forms and documents",
  history: "History",
};
type Tab = keyof typeof TABS;

/** Someone's record, for admins. */
export function PersonView({ id }: { id: string }) {
  const { path, revision } = usePay();
  const { data, error } = useLoaded<Person>(`${path}/people/${encodeURIComponent(id)}`, revision);
  if (error) return <p>{explain(error)}</p>;
  return data ? <Record person={data} own={false} /> : null;
}

/** What people see about themselves. */
export function MyRecord() {
  const { path, revision } = usePay();
  const { data, error } = useLoaded<Person>(`${path}/mine`, revision);
  if (error) return <p>{explain(error)}</p>;
  return data ? <Record person={data} own /> : null;
}

type Open = "personal" | "job" | "pay" | "end";

function Record({ person, own }: { person: Person; own: boolean }) {
  const { path, basics, reload } = usePay();
  const choices = useChoices();
  const view = useView();
  const [open, setOpen] = useState<Open>();
  const tabs = Object.keys(TABS).filter((key) => !(own && key === "history")) as Tab[];
  const tab = tabs.includes(view.get("tab") as Tab) ? (view.get("tab") as Tab) : "summary";
  const left = person.ended !== null && person.ended < basics.today;
  const edit = (what: Open, label: string) =>
    !own && (
      <button data-writes type="button" className="button button-quiet" onClick={() => setOpen(what)}>
        {label}
      </button>
    );
  const close = () => setOpen(undefined);

  return (
    <article className="record">
      <header className="view-head">
        <div className="person-head">
          <Avatar name={person.name} />
          <div>
            <h2>
              {person.name}
              {left && <span className="pill pill-voided">Left {showDay(person.ended)}</span>}
              {!left && person.ended && <span className="pill pill-partial">Last day {showDay(person.ended)}</span>}
              {person.time.clocked_in && <span className="pill pill-paid">Clocked in since {clock(person.time.clocked_in.slice(11, 16))}</span>}
            </h2>
            <p className="hint">
              {[person.job_title, person.location?.name, `Employee ${person.number}`].filter(Boolean).join(" · ")}
              {person.preferred_name && ` · Goes by ${person.preferred_name}`}
            </p>
          </div>
        </div>
        <div className="view-actions">
          {edit("job", "Change job")}
          {edit("pay", "Change pay")}
          {!own && !person.ended && edit("end", "End employment")}
          {!own && person.ended && (
            <Ask
              label="Take back last day"
              title={`Keep ${person.name}?`}
              action="Take back"
              onYes={() => post(`${path}/people/${person.id}/end/take-back`).then(reload)}
            >
              Their last day, {showDay(person.ended)}, is taken off. Timekeeping and payroll go on as before.
            </Ask>
          )}
        </div>
      </header>
      {person.flags && person.flags.length > 0 && (
        <section className="scenario-bar problems">
          <div>
            <strong>To check</strong>
            <ul>
              {person.flags.map((flag) => (
                <li key={flag}>{flag}</li>
              ))}
            </ul>
          </div>
        </section>
      )}
      <div className="subtabs" role="group" aria-label="Parts of the record">
        {tabs.map((key) => (
          <button key={key} type="button" aria-pressed={key === tab} onClick={() => view.set({ tab: key === "summary" ? null : key })}>
            {own && key === "documents" ? "Tax forms" : TABS[key]}
          </button>
        ))}
      </div>

      {tab === "summary" && <Summary person={person} own={own} />}
      {tab === "job" && <JobTab person={person} own={own} />}
      {tab === "personal" && <PersonalTab person={person} own={own} onEdit={() => setOpen("personal")} />}
      {tab === "time" && <TimeTab person={person} own={own} />}
      {tab === "pay" && <PayTab person={person} own={own} />}
      {tab === "documents" && <Documents person={person} own={own} />}
      {tab === "history" && <History person={person} />}

      {open === "personal" && <PersonalDialog person={person} onClose={close} />}
      {open === "job" && <JobDialog person={person} onClose={close} />}
      {open === "pay" && <PayDialog person={person} onClose={close} />}
      {open === "end" && <EndDialog person={person} onClose={close} />}
      {person.may_return !== undefined && person.may_return !== null && left && tab === "summary" && (
        <p className="hint">
          {choices.ends[person.end_kind!]}
          {person.end_reason && `: ${person.end_reason}`}. {person.may_return ? "May be hired again." : "Should not be hired again."}
        </p>
      )}
    </article>
  );
}

/** Facts that are there, side by side. */
function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="facts">
      {rows
        .filter(([, value]) => value !== null && value !== undefined && value !== "" && value !== false)
        .map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd className="lines">{value}</dd>
          </div>
        ))}
    </dl>
  );
}

function payNow(person: Person, today: string) {
  return person.rates.find((rate) => rate.starts <= today) ?? person.rates.at(-1)!;
}

function CodesOf({ codes, today }: { codes: Person["calendars"]; today: string }) {
  const now = codes.find((row) => row.starts <= today) ?? codes.at(-1);
  const next = codes.filter((row) => row !== now && row.starts > today).at(-1);
  return (
    <>
      {now?.code}
      {next && `, ${next.code} from ${showDay(next.starts)}`}
    </>
  );
}

const STATUS = { open: "Open", approved: "Approved", exported: "With payroll", paid: "Paid" };
const PILL = { open: "pill-voided", approved: "pill-partial", exported: "pill-partial", paid: "pill-paid" };

function Someone({ who, own }: { who: { id: number; name: string } | null; own: boolean }) {
  if (!who) return null;
  return own ? (
    who.name
  ) : (
    <Go view="person" params={{ id: who.id }}>
      {who.name}
    </Go>
  );
}

function Summary({ person, own }: { person: Person; own: boolean }) {
  const { basics } = usePay();
  const choices = useChoices();
  const now = payNow(person, basics.today);
  const latest = person.time.periods[0];
  const { year } = person;
  return (
    <>
      <dl className="tiles">
        <div className="tile">
          <dt>Pay</dt>
          <dd>{dollars(now.rate)}</dd>
          <dd className="tile-change">{now.kind === "hourly" ? "an hour" : "a year"}</dd>
        </div>
        <div className="tile">
          <dt>With us</dt>
          <dd>{inYears(person.months)}</dd>
          <dd className="tile-change">
            {person.months} months since {showDay(person.hired)}
          </dd>
        </div>
        <div className="tile">
          <dt>Gross pay in {year.year}</dt>
          <dd>{dollars(year.gross)}</dd>
          <dd className="tile-change">{dollars(year.net)} net</dd>
        </div>
        {person.leave.balances.slice(0, 2).map((row) => (
          <div key={row.code} className="tile">
            <dt>{row.name} left</dt>
            <dd>{amount(row.balance)} h</dd>
            <dd className="tile-change">{row.rate || "Added by an admin"}</dd>
          </div>
        ))}
      </dl>
      <div className="sides">
        <section className="plan-card">
          <h3>Job</h3>
          <Facts
            rows={[
              ["Manager", <Someone who={person.manager} own={own} />],
              ["Schedule", `${choices.schedules[person.schedule]}, ${person.weekly_hours} hours a week`],
              ["Worker type", choices.worker_types[person.worker_type]],
              ["Pay grade", person.grade?.code],
              ["Union", person.union?.name],
              ["SCA contract", person.sca?.name],
            ].filter(([name]) => name !== "Manager" || person.manager) as [string, ReactNode][]}
          />
          {person.reports.length > 0 && (
            <div>
              <h4>Direct reports</h4>
              <ul className="populus-list">
                {person.reports.map((row) => (
                  <li key={row.id}>
                    <Avatar name={row.name} />
                    <div>
                      <Someone who={row} own={own} />
                      <span className="hint">{row.job_title}</span>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
        <section className="plan-card">
          <h3>This pay period</h3>
          {latest ? (
            <Facts
              rows={[
                ["Period", span(latest)],
                ["Worked", `${hours(latest.worked) || "0.00"} h`],
                ["Leave", latest.leave > 0 && `${hours(latest.leave)} h`],
                ["Status", STATUS[latest.status]],
              ]}
            />
          ) : (
            <p className="hint">They don't work in it.</p>
          )}
          <h3>Contact</h3>
          <Facts
            rows={[
              ["Work email", person.email],
              ["Phone", person.phone],
              ["Emergency contact", person.contacts.filter((row) => row.kind === "emergency").map((row) => `${row.name}, ${row.phone}`).join("\n")],
            ]}
          />
        </section>
      </div>
    </>
  );
}

function JobTab({ person, own }: { person: Person; own: boolean }) {
  const { basics } = usePay();
  const choices = useChoices();
  const { grade, union, sca } = person;
  return (
    <>
      <section className="plan-card">
        <h3>Job</h3>
        <Facts
          rows={[
            ["Job title", person.job_title],
            ["Manager", person.manager && <Someone who={person.manager} own={own} />],
            ["Work location", person.location?.name],
            ["Works in", person.state],
            ["Labor account", person.labor],
            ["Hire date", showDay(person.hired)],
            ["Months worked", String(person.months)],
            ["Schedule", choices.schedules[person.schedule]],
            ["Hours per week", String(person.weekly_hours)],
            ["Worker type", choices.worker_types[person.worker_type]],
            ["Overtime", person.flsa_exempt ? "Exempt under the FLSA" : "Not exempt"],
          ]}
        />
      </section>
      <section className="plan-card">
        <h3>Pay</h3>
        <Facts
          rows={[
            ["Now", payOf(payNow(person, basics.today).kind, payNow(person, basics.today).rate)],
            ["Pay period code", <CodesOf key="codes" codes={person.calendars} today={basics.today} />],
            ["Pay grade", grade && [grade.code, grade.name].filter(Boolean).join(" ")],
            ["Range of the grade", grade?.least !== undefined && `${dollars(grade.least)} to ${dollars(grade.most!)} a year`],
          ]}
        />
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">From</th>
                <th className="number">Pay</th>
              </tr>
            </thead>
            <tbody>
              {person.rates.map((rate) => (
                <tr key={rate.starts}>
                  <td>{showDay(rate.starts)}</td>
                  <td className="number">{payOf(rate.kind, rate.rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {(union || sca) && (
        <section className="plan-card">
          <h3>Union and Service Contract Act</h3>
          <Facts
            rows={[
              ["Union", union && [union.name, union.number].filter(Boolean).join(", ")],
              ["Union contract ends", showDay(union?.ends ?? null)],
              ["SCA contract", sca?.name],
              ["Wage determination", sca?.number],
              ["Occupation", person.sca_occupation],
              ["Minimum wage", person.sca_wage !== null && `${dollars(person.sca_wage)} an hour`],
              ["Health and welfare", sca?.welfare != null && `${dollars(sca.welfare)} an hour`],
              ["SCA contract ends", showDay(sca?.ends ?? null)],
            ]}
          />
        </section>
      )}
    </>
  );
}

function PersonalTab({ person, own, onEdit }: { person: Person; own: boolean; onEdit: () => void }) {
  const { path, reload } = usePay();
  const choices = useChoices();
  const view = useView();
  const [adding, setAdding] = useState<"contact" | "credential">();
  const numbers = useNumbers([person.id]);
  const remove = (list: string, id: number, name: string) =>
    !own && (
      <Ask
        label="Delete"
        title={`Delete ${name}?`}
        action="Delete"
        className="text-button"
        onYes={() => post(`${path}/people/${person.id}/${list}/${id}/delete`).then(reload)}
      >
        The history keeps that it was there.
      </Ask>
    );
  return (
    <>
      <section className="plan-card">
        <div className="card-head">
          <h3>Personal details</h3>
          {!own && (
            <button data-writes type="button" className="button button-quiet" onClick={onEdit}>
              Edit
            </button>
          )}
        </div>
        <Facts
          rows={[
            ["Legal name", person.name],
            ["Preferred name", person.preferred_name],
            ["Birth date", showDay(person.birth_date)],
            [
              "Social Security number",
              person.ssn_last4 && (
                <>
                  {numbers.of(person.id, `XXX-XX-${person.ssn_last4}`)}{" "}
                  {!own && person.has_ssn && <NumbersButton numbers={numbers} className="text-button with-icon" />}
                </>
              ),
            ],
            ["Home address", person.address],
            ["State of residence", person.home_state],
            ["Work email", person.email],
            ["Personal email", person.personal_email],
            ["Phone", person.phone],
            ["Form I-9 completed", showDay(person.i9_done)],
            ["May work in the US until", showDay(person.authorized_until)],
          ]}
        />
        {own && <p className="hint">Ask an admin to correct anything here.</p>}
      </section>
      <section className="plan-card">
        <div className="card-head">
          <h3>Emergency contacts and dependents</h3>
          {!own && (
            <button data-writes type="button" className="button button-quiet" onClick={() => setAdding("contact")}>
              Add
            </button>
          )}
        </div>
        {person.contacts.length === 0 ? (
          <p className="hint">None yet.</p>
        ) : (
          <ul className="item-list">
            {person.contacts.map((row) => (
              <li key={row.id}>
                <span>
                  {row.name}
                  {row.relationship && <span className="hint"> {row.relationship}</span>}
                </span>
                <span className="hint">
                  {[row.kind === "emergency" ? "Emergency contact" : "Dependent", row.phone, row.birth_date && `Born ${showDay(row.birth_date)}`]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                {remove("contacts", row.id, row.name)}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="plan-card">
        <div className="card-head">
          <h3>Licenses, certifications and education</h3>
          {!own && (
            <button data-writes type="button" className="button button-quiet" onClick={() => setAdding("credential")}>
              Add
            </button>
          )}
        </div>
        {person.credentials.length === 0 ? (
          <p className="hint">None yet.</p>
        ) : (
          <ul className="item-list">
            {person.credentials.map((row) => (
              <li key={row.id}>
                <span>
                  {row.name}
                  {row.issuer && <span className="hint"> {row.issuer}</span>}
                </span>
                <span className="hint">
                  {[choices.credentials[row.kind], row.earned && `From ${showDay(row.earned)}`, row.expires && `Until ${showDay(row.expires)}`]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                {remove("credentials", row.id, row.name)}
              </li>
            ))}
          </ul>
        )}
      </section>
      {!own && (
        <p>
          <Ask
            label="Delete this record"
            title={`Delete ${person.name}?`}
            action="Delete for good"
            className="text-button"
            onYes={async () => {
              await post(`${path}/people/${person.id}/delete`);
              reload();
              view.go("people", {}, true);
            }}
          >
            Only for someone added by mistake. Their documents, history and timecards are deleted too, and that can't be undone. Someone
            who has been paid can't be deleted. End their employment instead.
          </Ask>
        </p>
      )}
      {adding === "contact" && <ContactDialog person={person} onClose={() => setAdding(undefined)} />}
      {adding === "credential" && <CredentialDialog person={person} onClose={() => setAdding(undefined)} />}
    </>
  );
}

function ContactDialog({ person, onClose }: { person: Person; onClose: () => void }) {
  const { path, reload } = usePay();
  const [typed, setTyped] = useState({ kind: "emergency", name: "", relationship: "", phone: "", birth_date: "" });
  const change = (changes: Partial<typeof typed>) => setTyped({ ...typed, ...changes });
  const isEmergency = typed.kind === "emergency";
  return (
    <Dialog
      title="Add a contact or dependent"
      action="Add"
      onSubmit={() => post(`${path}/people/${person.id}/contacts`, { ...typed, birth_date: typed.birth_date || null }).then(reload)}
      onClose={onClose}
    >
      <Pick label="Kind" value={typed.kind} onChange={(kind) => change({ kind })}>
        <option value="emergency">Emergency contact</option>
        <option value="dependent">Dependent</option>
      </Pick>
      <Field label="Name" required value={typed.name} onChange={(name) => change({ name })} />
      <Field label="Relationship" placeholder="Spouse" value={typed.relationship} onChange={(relationship) => change({ relationship })} />
      <Field label="Phone" type="tel" required={isEmergency} maxLength={40} value={typed.phone} onChange={(phone) => change({ phone })} />
      {!isEmergency && (
        <Field label="Birth date" type="date" value={typed.birth_date} onChange={(birth_date) => change({ birth_date })} />
      )}
    </Dialog>
  );
}

function CredentialDialog({ person, onClose }: { person: Person; onClose: () => void }) {
  const { path, reload } = usePay();
  const { credentials } = useChoices();
  const [typed, setTyped] = useState({ kind: "license", name: "", issuer: "", earned: "", expires: "" });
  const change = (changes: Partial<typeof typed>) => setTyped({ ...typed, ...changes });
  return (
    <Dialog
      title="Add a license, certification or education"
      action="Add"
      onSubmit={() =>
        post(`${path}/people/${person.id}/credentials`, {
          ...typed,
          earned: typed.earned || null,
          expires: typed.expires || null,
        }).then(reload)
      }
      onClose={onClose}
    >
      <Pick label="Kind" value={typed.kind} onChange={(kind) => change({ kind })}>
        {Object.entries(credentials).map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
      </Pick>
      <Field label="Name" required placeholder="Journeyman electrician" value={typed.name} onChange={(name) => change({ name })} />
      <Field label="Issued by" value={typed.issuer} onChange={(issuer) => change({ issuer })} />
      <div className="pair">
        <Field label="Earned on" type="date" value={typed.earned} onChange={(earned) => change({ earned })} />
        <Field
          label="Expires on"
          type="date"
          hint="The overview reminds you 60 days before."
          value={typed.expires}
          onChange={(expires) => change({ expires })}
        />
      </div>
    </Dialog>
  );
}

function TimeTab({ person, own }: { person: Person; own: boolean }) {
  const [adjusting, setAdjusting] = useState(false);
  const { periods } = person.time;
  return (
    <>
      <Head title="Time" detail="From Timekeeping, for the latest pay periods. Payroll pays it once it is approved and exported.">
        <Go tool="time" view={own ? "home" : "card"} params={own ? {} : { id: person.id }} className="button button-quiet">
          Open timecard
        </Go>
      </Head>
      {periods.length === 0 ? (
        <p className="empty">No pay periods yet.</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Pay period</th>
                <th className="number">Worked</th>
                <th className="number">Of it overtime</th>
                <th className="number">Leave</th>
                <th scope="col">Status</th>
                <th scope="col">Paycheck</th>
              </tr>
            </thead>
            <tbody>
              {periods.map((row) => (
                <tr key={row.first}>
                  <td>
                    <Go tool="time" view={own ? "home" : "card"} params={{ id: own ? null : person.id, first: row.first }}>
                      {span(row)}
                    </Go>
                  </td>
                  <td className="number">{hours(row.worked)}</td>
                  <td className="number">{hours(row.overtime)}</td>
                  <td className="number">{hours(row.leave)}</td>
                  <td>
                    <span className={`pill ${PILL[row.status]}`}>{STATUS[row.status]}</span>
                  </td>
                  <td>
                    {row.check && (
                      <Go tool="payroll" view="statement" params={{ id: row.check.id }}>
                        PR{row.check.number}
                      </Go>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Head title="Leave" detail={`${person.months} months worked since ${showDay(person.hired)}, which decides how fast it is earned.`}>
        {!own && person.leave.balances.length > 0 && (
          <button data-writes type="button" className="button button-quiet" onClick={() => setAdjusting(true)}>
            Adjust balance
          </button>
        )}
      </Head>
      {person.leave.balances.length === 0 ? <p className="empty">No leave balances yet.</p> : <Histories data={person.leave} />}
      {adjusting && <AdjustDialog data={person.leave} onClose={() => setAdjusting(false)} />}
    </>
  );
}

function PayTab({ person, own }: { person: Person; own: boolean }) {
  const { basics } = usePay();
  const { filings } = useChoices();
  const { year } = person;
  return (
    <>
      <section className="plan-card">
        <h3>{year.year} so far</h3>
        <Facts
          rows={[
            ["Gross pay", dollars(year.gross)],
            ["Taxes", dollars(year.taxes)],
            ["Deductions", dollars(year.deductions)],
            ["Net pay", dollars(year.net)],
            ["Employer pays on top", dollars(year.employer)],
          ]}
        />
      </section>
      <section className="plan-card">
        <div className="card-head">
          <h3>Withholding from Form W-4</h3>
          {!own && (
            <Go tool="payroll" view="employee" params={{ id: person.id }}>
              Change in Payroll
            </Go>
          )}
        </div>
        <Facts
          rows={[
            ["Filing status", filings[person.filing]],
            ["Two jobs or a working spouse", person.two_jobs ? "Yes" : "No"],
            ["Credits", person.credits > 0 && dollars(person.credits)],
            ["Other income", person.other_income > 0 && dollars(person.other_income)],
            ["Deductions", person.deductions > 0 && dollars(person.deductions)],
            ["Extra per paycheck", person.extra > 0 && dollars(person.extra)],
            ["Exempt", person.exempt && "From federal income tax"],
            ["State taxes", person.state],
          ]}
        />
      </section>
      {own ? (
        <section className="plan-card">
          <h3>Benefits and deductions</h3>
          {person.enrollments.length ? <EnrollmentTable rows={person.enrollments} today={basics.today} /> : <p className="hint">None.</p>}
        </section>
      ) : (
        <Enrollments employee={person} />
      )}
      <section>
        <h3>Paychecks</h3>
        <CheckTable rows={person.checks} />
      </section>
    </>
  );
}

const KINDS: { [kind: string]: string } = {
  hired: "Hired",
  personal: "Personal details",
  job: "Job change",
  pay: "Pay change",
  taxes: "Withholding",
  ended: "Employment ended",
  returned: "Last day taken back",
  document: "Document",
  opened: "Document opened",
};

function History({ person }: { person: Person }) {
  const [kind, setKind] = useState("");
  const events = person.events ?? [];
  const kinds = [...new Set(events.map((event) => event.kind))];
  const shown = events.filter((event) => !kind || event.kind === kind);
  return (
    <>
      <div className="plan-bar">
        <Pick label="Show" value={kind} onChange={setKind}>
          <option value="">Everything</option>
          {kinds.map((key) => (
            <option key={key} value={key}>
              {KINDS[key] ?? key}
            </option>
          ))}
        </Pick>
      </div>
      {shown.length === 0 && <p className="empty">Nothing has changed since Populus started keeping a history.</p>}
      <ul className="history plan-card">
        {shown.map((event, index) => (
          <li key={index}>
            <Happened event={event} />
          </li>
        ))}
      </ul>
    </>
  );
}

function Happened({ event }: { event: Happening }) {
  return (
    <>
      <strong>{KINDS[event.kind] ?? event.kind}</strong>, {showDay(event.day)}
      {event.reason && `: ${event.reason}`}
      <div className="hint">
        {event.who ? `By ${event.who}, ` : ""}
        {stamp(event.at)}
      </div>
      {event.changes.length > 0 && (
        <dl>
          {event.changes.map(([name, before, after], place) => (
            <div key={place} className="change">
              <dt>{name}</dt>
              <dd className="old">{before}</dd>
              <dd>{after}</dd>
            </div>
          ))}
        </dl>
      )}
    </>
  );
}
