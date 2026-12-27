import type { ReactNode } from "react";
import { dollars } from "../ledger/amounts";
import type { W2, W2Limits, W2State } from "./types";
import "./w2.css";
import { CODES } from "./w2text";

const COPIES = {
  B: "Copy B, To Be Filed With Employee’s FEDERAL Tax Return",
  C: "Copy C, For EMPLOYEE’S RECORDS (See Notice to Employee.)",
  2: "Copy 2, To Be Filed With Employee’s State, City, or Local Income Tax Return",
};
type Copy = keyof typeof COPIES;

const plain = (value: number | null | undefined) => (value === null || value === undefined ? "" : value.toFixed(2));

function Box({ name, title, className, children }: { name?: string; title: string; className?: string; children?: ReactNode }) {
  return (
    <div className={`w2-box ${className ?? ""}`}>
      <span className="w2-title">
        {name && <b>{name}</b>} {title}
      </span>
      <span className="w2-value">{children}</span>
    </div>
  );
}

/** One copy. A second page of the same copy only has more states and cities. */
function CopyOf({ copy, form, mark, rows, isFirst }: { copy: Copy; form: W2; mark: string; rows: W2State[]; isFirst: boolean }) {
  const splits = form.year >= 2026;
  const box = (name: string) => (isFirst ? plain(form.boxes[name]) : "");
  const coded = isFirst ? form.box12 : [];
  const twelve = Array.from({ length: Math.max(4, coded.length) }, (_, index) => coded[index]);
  const filled = [...rows, ...Array.from({ length: 2 - rows.length }, () => undefined)];
  return (
    <section className={`w2 w2-copy-${copy}`} aria-label={`Form W-2, copy ${copy}`}>
      {mark && <p className="w2-mark">{mark}</p>}
      <div className="w2-grid">
        <Box name="a" title="Employee’s social security number" className="w2-a">
          {form.employee.ssn}
        </Box>
        <div className="w2-box w2-omb">
          <span className="w2-title">OMB No. {form.year >= 2025 ? "1545-0029" : "1545-0008"}</span>
          <span className="w2-note">
            This information is being furnished to the Internal Revenue Service.
            {copy === "C" &&
              " If you are required to file a tax return, a negligence penalty or other sanction may be imposed on you if this income is taxable and you fail to report it."}
          </span>
        </div>
        <div className="w2-left">
          <Box name="b" title="Employer identification number (EIN)">
            {form.employer.ein}
          </Box>
          <Box name="c" title="Employer’s name, address, and ZIP code" className="w2-lines">
            {form.employer.name}
            {"\n"}
            {form.employer.address}
          </Box>
          <Box name="d" title="Control number">
            {form.employee.number}
          </Box>
          <Box name="e" title="Employee’s name">
            {form.employee.name}
          </Box>
          <Box name="f" title="Employee’s address and ZIP code" className="w2-lines">
            {form.employee.address}
          </Box>
        </div>
        <div className="w2-right">
          <Box name="1" title="Wages, tips, other compensation" className="w2-key">
            {box("1")}
          </Box>
          <Box name="2" title="Federal income tax withheld" className="w2-key">
            {box("2")}
          </Box>
          <Box name="3" title="Social security wages">
            {box("3")}
          </Box>
          <Box name="4" title="Social security tax withheld">
            {box("4")}
          </Box>
          <Box name="5" title="Medicare wages and tips">
            {box("5")}
          </Box>
          <Box name="6" title="Medicare tax withheld">
            {box("6")}
          </Box>
          <Box name="7" title="Social security tips">
            {box("7")}
          </Box>
          <Box name="8" title="Allocated tips">
            {box("8")}
          </Box>
          <Box name="10" title="Dependent care benefits">
            {box("10")}
          </Box>
          <Box name="11" title="Nonqualified plans">
            {box("11")}
          </Box>
          <div className="w2-stack">
            <div className="w2-box w2-checks">
              <span className="w2-title">
                <b>13</b>
              </span>
              {["Statutory employee", "Retirement plan", "Third-party sick pay"].map((name) => (
                <span key={name}>
                  {name}
                  <span className="w2-check">{isFirst && name === "Retirement plan" && form.retirement ? "X" : ""}</span>
                </span>
              ))}
            </div>
            <div className="w2-box w2-other">
              <span className="w2-title">
                <b>{splits ? "14a" : "14"}</b> Other
              </span>
              {isFirst &&
                form.box14.map((item, index) => (
                  <span key={index} className="w2-item">
                    <span>{item.label}</span>
                    <span>{plain(item.amount)}</span>
                  </span>
                ))}
            </div>
            {splits && (
              <Box name="14b" title="Treasury Tipped Occupation Code(s)">
                {isFirst && form.tip_codes.join("   ")}
              </Box>
            )}
          </div>
          <div className="w2-stack">
            {twelve.map((item, index) => (
              <div key={index} className="w2-box w2-twelve">
                <span className="w2-title">
                  <b>12{String.fromCharCode(97 + index)}</b> {index === 0 && "See instructions for box 12"}
                </span>
                <span className="w2-code">{item?.code}</span>
                <span className="w2-value">{plain(item?.amount)}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="w2-states">
          {["15 State", "Employer’s state ID number", "16 State wages, tips, etc.", "17 State income tax", "18 Local wages, tips, etc.", "19 Local income tax", "20 Locality name"].map(
            (title) => (
              <span key={title} className="w2-title">
                {title}
              </span>
            ),
          )}
          {filled.map((row, index) =>
            [row?.state, row?.id, plain(row?.wages), plain(row?.tax), plain(row?.local_wages), plain(row?.local_tax), row?.locality].map(
              (value, place) => (
                <span key={`${index}/${place}`} className="w2-value">
                  {value}
                </span>
              ),
            ),
          )}
        </div>
      </div>
      <footer className="w2-foot">
        <span>
          Form <b className="w2-name">W-2</b> Wage and Tax Statement
        </span>
        <b className="w2-year">{form.year}</b>
        <span>Department of the Treasury — Internal Revenue Service</span>
        <b className="w2-label">{COPIES[copy]}</b>
      </footer>
    </section>
  );
}

/** Everything an employee gets: copies B and C, copy 2 where a state or city taxes pay, and the notices. */
export function W2Copies({ form, mark, limits }: { form: W2; mark: string; limits: W2Limits }) {
  const pages: W2State[][] = [];
  for (let start = 0; start === 0 || start < form.states.length; start += 2) pages.push(form.states.slice(start, start + 2));
  const copies: Copy[] = form.states.length > 0 ? ["B", "C", 2] : ["B", "C"];
  return (
    <div className="w2-paper">
      <div className="w2-scroll" role="region" aria-label="Form W-2" tabIndex={0}>
        {copies.flatMap((copy) =>
          pages.map((rows, page) => (
            <CopyOf key={`${copy}/${page}`} copy={copy} form={form} mark={mark} rows={rows} isFirst={page === 0} />
          )),
        )}
      </div>
      <Notices form={form} limits={limits} />
    </div>
  );
}

function Notices({ form, limits }: { form: W2; limits: W2Limits }) {
  const { year } = form;
  const has = (box: string) => form.boxes[box] !== undefined;
  const fourteen = year >= 2026 ? "14a" : "14";
  return (
    <section className="w2-notices">
      <h3>Notice to Employee</h3>
      <p>
        <b>Do you have to file?</b> Refer to the Form 1040 instructions to determine if you are required to file a tax return. Even
        if you don’t have to file a tax return, you may be eligible for a refund if box 2 shows an amount or if you are eligible
        for any credit.
      </p>
      <p>
        <b>Earned income tax credit (EITC).</b> You may be able to take the EITC for {year} if your adjusted gross income (AGI) is
        less than a certain amount. The amount of the credit is based on income and family size. Workers without children could
        qualify for a smaller credit. You and any qualifying children must have valid social security numbers (SSNs). You can’t
        take the EITC if your investment income is more than the specified amount for {year} or if income is earned for services
        provided while you were an inmate at a penal institution. For {year} income limits and more information, visit
        www.irs.gov/EITC. See also Pub. 596. Any EITC that is more than your tax liability is refunded to you, but only if you
        file a tax return.
      </p>
      <p>
        <b>Employee’s social security number (SSN).</b> For your protection, this form may show only the last four digits of your SSN.
        Your employer reports your complete SSN to the Social Security Administration (SSA) and the IRS.
      </p>
      <p>
        <b>Corrections.</b> If your name, SSN, or address is incorrect, correct Copies B, C, and 2 and ask your employer to correct
        your employment record. Be sure to ask the employer to file Form W-2c, Corrected Wage and Tax Statement, with the SSA to
        correct any name, SSN, or money amount error reported to the SSA on Form W-2. If your name and SSN are correct but aren’t
        the same as shown on your social security card, ask for a new card at any SSA office or by calling 800-772-1213.
      </p>
      <p>
        <b>Credit for excess taxes.</b> If you had more than one employer in {year} and more than{" "}
        {dollars(limits.most_social_security)} in social security taxes were withheld, you may be able to claim a credit for the
        excess against your federal income tax. See the Form 1040 instructions.
      </p>
      <h3>Instructions for Employee</h3>
      <p>
        <b>Box 1.</b> Enter this amount on the wages line of your tax return. <b>Box 2.</b> Enter this amount on the federal income
        tax withheld line of your tax return.
      </p>
      <p>
        <b>Box 5.</b> You may be required to report this amount on Form 8959. <b>Box 6.</b> This amount includes the 1.45% Medicare
        tax withheld on all Medicare wages and tips shown in box 5, as well as the 0.9% Additional Medicare Tax on any of those
        Medicare wages and tips above {dollars(limits.extra_medicare_from)}.
      </p>
      {has("8") && (
        <p>
          <b>Box 8.</b> This amount is not included in box 1, 3, 5, or 7. You must file Form 4137 with your income tax return to
          report at least the allocated tip amount unless you can prove with adequate records that you received a smaller amount.
        </p>
      )}
      {has("10") && (
        <p>
          <b>Box 10.</b> This amount includes the total dependent care benefits that your employer paid to you or incurred on your
          behalf. Any amount over your employer’s plan limit is also included in box 1. See Form 2441.
        </p>
      )}
      {has("11") && (
        <p>
          <b>Box 11.</b> This amount is reported in box 1 if it is a distribution made to you from a nonqualified deferred
          compensation plan, or included in box 3 or 5 if it is a prior year deferral that became taxable for social security and
          Medicare taxes this year.
        </p>
      )}
      {form.box12.length > 0 && (
        <p>
          <b>Box 12.</b> The codes on this form mean:
        </p>
      )}
      {form.box12.map((item) => (
        <p key={item.code} className="w2-indent">
          <b>{item.code}</b> — {CODES[item.code]}
          {(item.code === "D" || item.code === "AA") &&
            ` Elective deferrals (code D) and designated Roth contributions (code AA) under all plans are generally limited to a total of ${dollars(limits.deferral_limit)}, and more from age 50. See Pub. 525.`}
        </p>
      ))}
      {form.retirement && (
        <p>
          <b>Box 13.</b> If the “Retirement plan” box is checked, special limits may apply to the amount of traditional IRA
          contributions you may deduct. See Pub. 590-A.
        </p>
      )}
      {form.box14.length > 0 && (
        <p>
          <b>Box {fourteen}.</b> Employers may use this box to report information such as state disability insurance taxes withheld,
          union dues, health insurance premiums deducted, or educational assistance payments.
          {year === 2025 && " Qualified overtime and tips are here so that you can figure the deductions on Schedule 1-A (Form 1040)."}
        </p>
      )}
      {form.tip_codes.length > 0 && (
        <p>
          <b>Box 14b.</b> The Treasury Tipped Occupation Code(s) for your tipped occupation(s):{" "}
          {form.tip_codes.map((code) => `${code} ${limits.tip_names[code] ?? "not on the list"}`).join(", ")}. Use the code(s) and the
          amount of tips reported in box 12 (code TP) when determining the qualified tip deduction in Part II of Schedule 1-A (Form
          1040). If the occupation code 000 is used, and no other code is included in box 14b, your cash tips are not qualified
          tips; do not use the amount reported in box 12 (code TP) for the deduction for qualified tips.
        </p>
      )}
      <p>
        <b>Note:</b> Keep Copy C of Form W-2 for at least 3 years after the due date for filing your income tax return. To help
        protect your social security benefits, keep Copy C until you begin receiving social security benefits. Separate the copies
        carefully.
      </p>
      <p>
        For the latest information about Form W-2, go to www.irs.gov/FormW2.
      </p>
    </section>
  );
}
