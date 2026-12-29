"""The tabs of Timekeeping and Payroll that a user group can be given, and what each address needs.

Both applications and Populus have the same addresses, so each rule names the tabs of all three that use it.
"""

from orinwon.access import Level
from orinwon.pages import Area, Rule

TIME_AREAS = {
    "timecards": Area("Timecards"),
    "types": Area("Pay types"),
    "leave": Area("Leave"),
    "corrections": Area("Corrections"),
    "employees": Area("Employees"),
    "labor": Area("Labor accounts"),
    "periods": Area("Pay periods"),
    "settings": Area("Setup"),
}
PAY_AREAS = {
    "runs": Area("Pay runs"),
    "employees": Area("Employees"),
    "types": Area("Pay types"),
    "plans": Area("Benefits"),
    "taxes": Area("Taxes"),
    "owed": Area("To pay"),
    "quarters": Area("Quarterly taxes"),
    "w2s": Area("W-2s"),
    "reports": Area("Reports"),
    "accounts": Area("Ledger accounts"),
    "periods": Area("Pay periods"),
    "settings": Area("Setup"),
}
OWN, READ, FULL = Level.OWN, Level.READ, Level.FULL


def _time(*areas: str) -> tuple[str, ...]:
    return tuple(f"payroll/timekeeping/{area}" for area in areas)


def _pay(*areas: str) -> tuple[str, ...]:
    return tuple(f"payroll/payroll/{area}" for area in areas)


TIME, PAY, PEOPLE = "payroll/timekeeping", "payroll/payroll", "hr/populus"
RECORDS = f"{PEOPLE}/people"
EMPLOYEES = (*_time("employees"), *_pay("employees"))


def both(path: str, *areas: str) -> list[Rule]:
    """Reading and changing, in the same tabs."""
    return [Rule("GET", path, READ, areas), Rule("POST", path, FULL, areas)]


RULES = [
    Rule("GET", "/basics", OWN),
    # What is about whoever is logged in
    Rule("*", "/me(/punch|/approve)?", OWN, (TIME,)),
    Rule("GET", "/me/leave", OWN, (TIME, PEOPLE)),
    Rule("GET", "/me/benefits", OWN, (PAY, PEOPLE)),
    Rule("*", "/me/.+", OWN, (PAY,)),
    # Other people's are for those who can read pay runs or employees
    Rule("GET", "/statements/[^/]+", OWN, (PAY, *_pay("runs", "employees"))),
    # Timekeeping
    *both("/(timecards(/.+)?|exports(/.+)?|approve-all)", *_time("timecards")),
    Rule("POST", "/corrections", FULL, _time("timecards", "corrections")),
    *both("/corrections(/.+)?", *_time("corrections")),
    Rule("GET", "/leave/people/[^/]+", READ, (*_time("leave"), RECORDS)),
    Rule("POST", "/leave/people/[^/]+/adjust", FULL, (*_time("leave"), RECORDS)),
    *both("/leave(/.+)?", *_time("leave")),
    Rule("GET", "/pay-types", READ, (*_time("types", "timecards"), *_pay("types"))),
    Rule("POST", "/pay-types(/.+)?", FULL, (*_time("types"), *_pay("types"))),
    Rule("POST", "/labor(/.+)?", FULL, _time("labor")),
    # Employees
    Rule("POST", "/numbers", FULL, (*_pay("w2s", "quarters"), RECORDS)),
    # Benefits and leave balances are on a record in Populus too.
    Rule("POST", "/employees/[^/]+/(plans|enrollments)/.+", FULL, (*EMPLOYEES, RECORDS)),
    *both("/employees(/.+)?", *EMPLOYEES),
    Rule("GET", "/places", READ, (*EMPLOYEES, *_pay("taxes"))),
    Rule("GET", "/plans", READ, (*_pay("plans"), *EMPLOYEES, RECORDS)),
    # Payroll
    Rule("POST", "/plans(/.+)?", FULL, _pay("plans")),
    *both("/(taxes|tax-figures|tax-updates|state-rates)(/.+)?", *_pay("taxes")),
    *both("/(runs|retro)(/.+)?", *_pay("runs")),
    *both("/calendars(/.+)?", *_time("periods"), *_pay("periods")),
    *both("/owed", *_pay("owed")),
    Rule("GET", "/accounts", READ, (*_pay("accounts", "settings"), *_time("settings"))),
    Rule("POST", "/accounts", FULL, _pay("accounts")),
    *both("/(w2s(/.+)?|w2-file|employer)", *_pay("w2s")),
    *both("/(quarters(/.+)?|deposits)", *_pay("quarters")),
    Rule("GET", "/reports/.+", READ, _pay("reports")),
    Rule("POST", "/settings", FULL, (*_time("settings"), *_pay("settings"))),
    Rule("POST", "/example(/remove)?", FULL, (*_time("settings"), *_pay("settings"))),
]
