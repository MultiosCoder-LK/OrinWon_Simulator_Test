/** What the codes in box 12 mean, from the instructions for employees on Form W-2. */
export const CODES: Record<string, string> = {
  A: "Uncollected Social Security tax on tips. Include this tax on Form 1040. See the Form 1040 instructions.",
  B: "Uncollected Medicare tax on tips. Include this tax on Form 1040. See the Form 1040 instructions.",
  D: "Elective deferrals to a section 401(k) cash or deferred arrangement.",
  J: "Nontaxable sick pay (information only, not included in box 1, 3, or 5).",
  W: "Employer contributions (including amounts you elected to contribute using a section 125 (cafeteria) plan) to your health savings account. Report on Form 8889.",
  AA: "Designated Roth contributions under a section 401(k) plan.",
  DD: "Cost of employer-sponsored health coverage. The amount reported with code DD is not taxable.",
  FF: "Permitted benefits under a qualified small employer health reimbursement arrangement.",
  TA: "Employer contributions under a section 128 Trump account contribution program paid to a Trump account of an employee or a dependent of an employee.",
  TP: "Total amount of cash tips reported to the employer. “Cash tips” includes tips received in cash, charged, or under a tip-sharing arrangement. Use this amount when determining the qualified tip deduction in Part II of Schedule 1-A (Form 1040).",
  TT: "Total amount of qualified overtime compensation. Use this amount when determining the qualified overtime compensation deduction in Part III of Schedule 1-A (Form 1040).",
};
