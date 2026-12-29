"""Fills an empty database with the sample company, through the same functions that the website uses.

Everything hangs together: people are hired in Populus, their timecards go to payroll, payroll posts to the
ledger next to invoices and bills, and the budget compares itself with what the ledger has.
"""

import heapq
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import count

from psycopg import Connection

from orinwon.vault import Vault
from sections.accounting.ledger import books, parties, reconcile, vendor_1099s
from sections.accounting.ledger.books import Header, Line
from sections.accounting.ledger.chart import load_accounts
from sections.accounting.ledger.reports import add_months
from sections.finance.budget import setup
from sections.finance.budget.store import Plan
from sections.hr.populus import documents, lists, records
from sections.payroll.engine import leave, numbers, paytypes, people, places, posting, quarters, runs, timecards, w2
from sections.payroll.engine.federal import FILINGS
from sections.payroll.engine.leave import Rule
from sections.payroll.engine.people import Rate
from sections.payroll.engine.periods import Period, load_settings, period_of

from . import pdf
from .company import (
    ADDRESS, CUSTOMERS, EIN, GRADES, LABOR, LATE, LEAVE, LOCATIONS, MEDICAL, NAME, PAY_TYPES, SCA, STAFF, TAXED, UNEMPLOYMENT, UNION, VENDORS, W9S, Employee,
)  # fmt: skip

DAY = timedelta(days=1)
WOBBLE = (100, 103, 98, 106, 101, 109, 99, 104, 111, 102, 107, 97)
# The dates in company.py are for this year. For another one they all move along.
WRITTEN_FOR = 2026


def build(db: Connection, vault: Vault, user_id: int | None, today: date) -> None:
    # Early in a year there isn't enough to look at, so it starts a year sooner.
    Company(db, vault, user_id, today, today.year if today.month > 3 else today.year - 1).build()


def add_w9s(db: Connection, vault: Vault, vendors: dict[str, int], day: date) -> None:
    """What the vendors' 1099s need. Numbers that start with 00 are never given out."""
    for number, (name, (box, kind, is_in)) in enumerate(W9S.items(), 1):
        place = {"street": f"{100 + (number - 1) * 25} Example Street", "room": "", "city": "Baltimore", "state": "MD", "zip": "21202"}
        vendor_1099s.save_tax(
            db, vault, vendors[name], f"00-55501{number:02}" if is_in else "", box=box, name=name, **{"class": kind},
            attorney=False, tin_kind="ein", tip_code="", w9_day=day if is_in else None, **place,
        )  # fmt: skip
    payer = vendor_1099s.payer(db)
    vendor_1099s.save_payer(db, {"MD": "00000000"}, **{key: value for key, value in payer.items() if key != "states"} | {"phone": "410-555-0100"})


def holidays(year: int) -> set[date]:
    def nth(month: int, weekday: int, number: int) -> date:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (number - 1))

    memorial = max(day for day in (date(year, 5, 31) - timedelta(days=n) for n in range(7)) if day.weekday() == 0)
    fixed = [date(year, 1, 1), date(year, 6, 19), date(year, 7, 4), date(year, 12, 25)]
    # One on a weekend is taken on the workday next to it.
    observed = {day - DAY if day.weekday() == 5 else day + DAY if day.weekday() == 6 else day for day in fixed}
    return observed | {nth(1, 0, 3), memorial, nth(9, 0, 1), nth(11, 3, 4)}


class Company:
    def __init__(self, db: Connection, vault: Vault, user_id: int | None, today: date, year: int) -> None:
        self.db, self.vault, self.user, self.today, self.year = db, vault, user_id, today, year
        self.settings = load_settings(db)
        self.free = holidays(year) | holidays(year + 1)
        self.ids: dict[str, int] = {}
        # The first pay day is the first one of the year.
        first = period_of(self.settings, date(year, 1, 1) - timedelta(days=21))
        while first.pay_day.year < year:
            first = self.after(first)
        self.first = first
        self.staff = [who for who in STAFF if self.day(who.hired) <= today]
        self.events: list[tuple[date, int, Callable]] = []
        self.order = count()

    def build(self) -> None:
        self.set_up()
        for number, employee in enumerate(self.staff, 1):
            self.hire(employee, number)
        self.leave_balances()
        self.timecards()
        self.plan_business()
        self.plan_payroll()
        while self.events:
            day, _, event = heapq.heappop(self.events)
            event(day)
        self.returns()
        self.reconciliations()
        self.budget()
        # The history was made all at once, but it should read as if it was kept over the years.
        self.db.execute("UPDATE hr_events SET at = day + time '10:00' WHERE day <= %s", (self.today,))
        self.db.execute("UPDATE hr_documents SET at = signed + time '10:00' WHERE signed IS NOT NULL")

    def after(self, period: Period) -> Period:
        return period_of(self.settings, period.last + DAY)

    def day(self, typed: str) -> date:
        """A date from company.py, moved to the year that the sample is for."""
        day = date.fromisoformat(typed if len(typed) > 5 else f"{WRITTEN_FOR}-{typed}")
        return day if self.year == WRITTEN_FOR else day.replace(year=day.year + self.year - WRITTEN_FOR, day=min(day.day, 28))

    def at(self, day: date, event: Callable) -> None:
        if day <= self.today:
            heapq.heappush(self.events, (day, next(self.order), event))

    # People

    def set_up(self) -> None:
        db, user = self.db, self.user
        states = {state: f"SAMPLE-{state}" for state in UNEMPLOYMENT}
        db.execute("UPDATE ledger_settings SET company = %s", (NAME,))
        w2.save_employer(db, NAME, EIN, ADDRESS, states, False)
        for state, percent in UNEMPLOYMENT.items():
            for year in (self.year, self.year + 1):
                places.save_employer_rate(db, state, year, Decimal(percent))
        self.labor = {key: people.save_labor(db, None, code, name, direct, True) for key, (code, name, direct) in LABOR.items()}
        self.locations = {
            key: lists.save(db, "locations", None, {"name": name, "address": address, "state": state, "active": True})
            for key, (name, address, state) in LOCATIONS.items()
        }
        self.grades = {
            code: lists.save(db, "grades", None, {"code": code, "name": name, "least": Decimal(least), "most": Decimal(most), "active": True})
            for code, (name, least, most) in GRADES.items()
        }
        ends = date(self.year + 2, 4, 30)
        agreement = {"active": True, "ends": ends, "welfare": None}
        self.union = lists.save(db, "agreements", None, agreement | {"kind": "union", "name": UNION[0], "number": UNION[1]})
        self.sca = lists.save(db, "agreements", None, agreement | {"kind": "sca", "name": SCA[0], "number": SCA[1], "welfare": Decimal(SCA[2])})
        self.pay_types = {}
        for name, (kind, how, value, whose, rule) in PAY_TYPES.items():
            rule = paytypes.Rule(self.first.first, how, Decimal(value), agreements=(self.sca if whose == "sca" else self.union,), **rule)
            self.pay_types[name] = paytypes.save(db, self.user, None, name, kind, None, rule)
        plan = people.save_plan
        self.medical = plan(
            db, None, "Medical insurance", "health", None, True, provider="Example Health", on_w2=True, costs_from=date(2015, 1, 1),
            levels=[people.Level(None, name, Decimal(own), Decimal(theirs)) for name, own, theirs in MEDICAL],
        )  # fmt: skip
        self.dental = plan(db, None, "Dental insurance", "health", None, True, provider="Example Dental")
        self.retirement = plan(db, None, "401(k)", "401k", None, True, provider="Example Retirement")
        self.dues = plan(db, None, "Union dues", "after_tax", None, True, provider=UNION[0])
        types, starts = leave.load_types(db), self.first.first
        pto = Rule(starts, "period", Decimal("3.08"), steps=((12, Decimal("3.70")), (36, Decimal("4.62")), (60, Decimal("6.16"))), most=Decimal(240), carry=Decimal(80))
        leave.save_rule(db, user, types["PTO"], pto)
        leave.save_rule(db, user, types["SICK"], Rule(starts, "hours", Decimal(1), most=Decimal(80)))

    def hire(self, who: Employee, number: int) -> None:
        db, user, hired = self.db, self.user, self.day(who.hired)
        first, last = who.name.split()[0], who.name.split()[-1]
        street, city, state, zip = who.home
        personal = {
            "name": who.name, "preferred_name": who.preferred, "email": f"{first}.{last}@larkhaven.example".lower(),
            "personal_email": f"{first}.{last}@example.com".lower(), "phone": f"555-01{number:02}", "birth_date": date.fromisoformat(who.born),
            "street": street, "city": city, "home_state": state, "zip": zip, "i9_done": hired if who.i9 else None, "authorized_until": None, "user_id": None,
        }  # fmt: skip
        job = {
            "job_title": who.before[0] if who.before else who.title, "manager_id": self.ids.get(who.manager), "location_id": self.locations[who.place],
            "state": "", "labor_id": self.labor[who.labor], "schedule": "full" if who.hours >= 30 else "part", "weekly_hours": Decimal(who.hours),
            "worker_type": who.worker, "grade_id": self.grades[who.grade], "flsa_exempt": who.exempt, "union_id": self.union if who.union else None,
            "sca_id": self.sca if who.sca else None, "sca_occupation": who.sca[0] if who.sca else "",
            "sca_wage": Decimal(who.sca[1]) if who.sca else None, "hired": hired,
        }  # fmt: skip
        id = self.ids[who.key] = records.hire(db, user, personal, job, Rate(hired, who.kind, Decimal(who.pay)), self.today, {})
        number_typed = f"90000{number:04}"
        db.execute(
            "UPDATE pay_employees SET ssn_last4 = %s, ssn_encrypted = %s WHERE id = %s", (number_typed[-4:], self.vault.encrypt(number_typed), id)
        )
        if who.before:
            _, day, reason = who.before
            records.change_job(db, user, id, job | {"job_title": who.title}, self.day(day), reason, {})
        for day, pay, reason in who.raises:
            if self.day(day) <= self.today:
                records.change_pay(db, user, id, Rate(self.day(day), who.kind, Decimal(pay)), reason)
        self.taxes(who, id, hired)
        self.benefits(who, id, hired)
        contact = {"kind": "emergency", "name": who.contact[0], "relationship": who.contact[1], "phone": f"555-01{number + 40:02}", "birth_date": None}
        records.add_contact(db, user, id, contact, hired)
        for name, relationship, born in who.dependents:
            dependent = {"kind": "dependent", "name": name, "relationship": relationship, "phone": "", "birth_date": date.fromisoformat(born)}
            records.add_contact(db, user, id, dependent, hired)
        # Some run out soon or did already, whenever the sample is made.
        near = {"SOON": self.today + timedelta(days=38), "PAST": self.today - timedelta(days=12)}
        for kind, name, issuer, earned, expires in who.credentials:
            ends = near.get(expires) or (self.day(expires) if expires else None)
            earned_on = date.fromisoformat(earned)
            records.add_credential(db, user, id, {"kind": kind, "name": name, "issuer": issuer, "earned": earned_on, "expires": ends}, hired)
        if who.ended and self.day(who.ended[0]) <= self.today:
            day, kind, reason, may_return = who.ended
            records.end(db, user, id, self.day(day), kind, reason, may_return)

    def taxes(self, who: Employee, id: int, hired: date) -> None:
        zero = Decimal(0)
        w4 = {"filing": "single", "two_jobs": False, "credits": "0", "places": []} | who.w4
        details = w4 | {
            "credits": Decimal(w4["credits"]), "other_income": zero, "deductions": zero, "extra": zero, "exempt": False, "state_allowances": 0,
            "state_extra": zero, "state_percent": None, "state_exempt": False, "tip_code": "",
            "places": [{"place": place, "resident": True} for place in w4["places"]],
        }  # fmt: skip
        people.save_taxes(self.db, self.user, id, details, hired)
        signed = f"{hired:%B %-d, %Y}"
        two_jobs = "Yes" if w4["two_jobs"] else "No"
        lines = [f"Name: {who.name}", f"Filing status: {FILINGS[w4['filing']]}", f"Step 2, two jobs: {two_jobs}", f"Step 3, credits: ${Decimal(w4['credits']):,.0f}",
                 f"Signed: {signed}"]  # fmt: skip
        file = f"{who.name.replace(' ', '-')}"
        add = documents.add
        add(self.db, self.vault, self.user, id, "w4", f"W-4-{file}.pdf", pdf.page("Employee's Withholding Certificate (Form W-4)", lines), hired, True, hired)
        if who.home[2] == "MD":
            lines = [f"Name: {who.name}", "Exemptions: 0", f"Signed: {signed}"]
            add(self.db, self.vault, self.user, id, "state_tax", f"MW507-{file}.pdf", pdf.page("Maryland withholding certificate", lines), hired, True, hired)
        pay = f"{who.title if not who.before else who.before[0]}, {people.pay_in_words(Rate(hired, who.kind, Decimal(who.pay)))}"
        lines = [f"To: {who.name}", f"We are glad to offer you this job: {pay}.", f"Your first day is {signed}.", NAME]
        add(self.db, self.vault, self.user, id, "offer", f"Offer-{file}.pdf", pdf.page("Offer letter", lines), hired, True, hired)

    def benefits(self, who: Employee, id: int, hired: date) -> None:
        def enroll(plan: int, unit: str = "amount", value: str = "0", employer: tuple = ("amount", "0", "0"), level: int | None = None) -> None:
            people.save_enrollment(self.db, id, plan, {
                "level_id": level, "employee_unit": unit, "employee_value": Decimal(value), "employer_unit": employer[0],
                "employer_value": Decimal(employer[1]), "match_cap": Decimal(employer[2]), "annual_limit": None, "starts": hired,
            })  # fmt: skip

        if who.medical:
            levels = people.load_plans(self.db)[self.medical]["levels"]
            enroll(self.medical, level=next(level["id"] for level in levels if level["name"] == who.medical))
            enroll(self.dental, value="9.50", employer=("amount", "14", "0"))
        if who.retirement:
            enroll(self.retirement, "percent", who.retirement, ("match", "100", "4"))
        if who.union:
            enroll(self.dues, value="28")

    # Time

    def leave_balances(self) -> None:
        """Those who were there before the first pay period bring what they had left."""
        for number, who in enumerate(self.staff):
            if self.day(who.hired) < self.first.first:
                share = Decimal(who.hours) / 40
                for code, hours in (("PTO", 32 + number * 7 % 25), ("SICK", 16 + number * 5 % 17)):
                    balance = (hours * share).quantize(Decimal("0.01"))
                    leave.adjust(self.db, self.user, self.ids[who.key], code, self.first.first, "set", balance, "Balance from the old system", self.today)

    def timecards(self) -> None:
        """What people worked up to yesterday. Leave goes through the same checks as on the website."""
        away: dict[tuple[str, date], str] = {}
        for key, first, length, code in LEAVE:
            if key not in self.ids:
                continue
            day = self.day(first)
            while length:
                if day.weekday() < 5 and day not in self.free:
                    away[key, day] = code
                    length -= 1
                day += DAY
        # Someone asked for days off that are still ahead.
        ahead = self.today + timedelta(days=17)
        away |= {("owen", ahead + timedelta(days=n)): "PTO" for n in range(3) if (ahead + timedelta(days=n)).weekday() < 5}
        shifts = []
        for number, who in enumerate(self.staff):
            starts, ends = max(self.first.first, self.day(who.hired)), self.day(who.ended[0]) if who.ended else self.today - DAY
            hours = 8 if who.hours == 40 else who.hours // 5
            for day in (starts + timedelta(days=n) for n in range((min(ends, self.today - DAY) - starts).days + 1)):
                if who.union and day.weekday() == 5 and (day.toordinal() // 7 + number) % 5 == 0:
                    # Someone of the crew is on call.
                    begins = datetime.combine(day, time(9))
                    shifts.append((self.ids[who.key], self.labor[who.labor], begins, begins + timedelta(hours=4)))
                if day.weekday() < 5 and (who.key, day) not in away and who.kind == "hourly":
                    if day in self.free:
                        away[who.key, day] = "HOL"
                    else:
                        shifts += self.shifts(who, number, day, hours)
        with self.db.cursor() as cursor:
            cursor.executemany("INSERT INTO pay_shifts (employee_id, labor_id, starts, stops) VALUES (%s, %s, %s, %s)", shifts)
        # The federal site has a day of work with hazards now and then.
        self.db.execute(
            """
            INSERT INTO pay_shift_types (shift_id, type_id)
            SELECT id, %s FROM pay_shifts WHERE employee_id = %s AND (starts::date - date '2000-01-01') %% 9 = 0
            """,
            (self.pay_types["Hazard pay"], self.ids["samuel"]),
        )
        for (key, day), code in sorted(away.items(), key=lambda one: (one[0][1], one[0][0])):
            who = next(who for who in self.staff if who.key == key)
            if (day < self.today or key == "owen") and not (who.ended and day > self.day(who.ended[0])):
                entry = {"code": code, "hours": Decimal(8 if who.hours == 40 else who.hours // 5)}
                timecards.save_day(self.db, self.user, self.ids[key], day, [], [entry])

    def shifts(self, who: Employee, number: int, day: date, hours: int) -> list[tuple]:
        begins = datetime.combine(day, time(8 if who.place == "hq" else 7)) + timedelta(minutes=(day.toordinal() * 7 + number * 3) % 6)
        extra = 90 if hours == 8 and (day.toordinal() + number * 5) % 11 == 0 else 0
        id, labor = self.ids[who.key], self.labor[who.labor]
        if hours <= 5:
            return [(id, labor, begins, begins + timedelta(hours=hours))]
        lunch = begins + timedelta(hours=4)
        back = lunch + timedelta(minutes=30)
        # The foreman does paperwork on Friday afternoons.
        afternoon = self.labor["office"] if who.key == "joe" and day.weekday() == 4 else labor
        shifts = [(id, labor, begins, lunch), (id, afternoon, back, back + timedelta(hours=hours - 4, minutes=extra))]
        if who.union and day.weekday() == 2 and (day.toordinal() // 7 + number) % 5 == 2:
            # A customer without heat or cooling called in the evening.
            shifts.append((id, labor, datetime.combine(day, time(18)), datetime.combine(day, time(20, 30))))
        return shifts

    # Payroll

    def plan_payroll(self) -> None:
        period, periods = self.first, []
        while period.last < self.today:
            periods.append(period)
            period = self.after(period)
        # The newest one is left to approve, export and pay.
        for number, period in enumerate(periods[:-1]):
            self.at(period.last, lambda day, period=period: self.export(period))
            self.at(period.pay_day, lambda day, period=period, number=number: self.pay(period, number))
        self.at(date(self.year, 12, 18), self.bonuses)
        for month in range(1, 13):
            end = add_months(date(self.year, month, 1), 1) - DAY
            self.at(end, self.count_owed)

    def export(self, period: Period) -> None:
        timecards.approve_all(self.db, self.user, self.settings, period.first)
        timecards.export(self.db, self.user, self.settings, period.first, self.today)

    def pay(self, period: Period, number: int) -> None:
        run = runs.start(self.db, self.user, "regular", period.first, period.pay_day)
        if number % 6 == 5:
            runs.add(self.db, run, self.ids["rachel"], "COMM", Decimal(2400 + number * 60), "Commission for the quarter")
        runs.finish(self.db, self.user, run)

    def bonuses(self, day: date) -> None:
        run = runs.start(self.db, self.user, "extra", None, day)
        for key, amount in (("marcus", 4000), ("priya", 3500), ("hannah", 2000), ("luis", 2000), ("rachel", 2500), ("owen", 750), ("joe", 1200)):
            runs.add(self.db, run, self.ids[key], "BONUS", Decimal(amount), "Year-end bonus")
        runs.finish(self.db, self.user, run)

    def count_owed(self, end: date) -> None:
        """What payroll holds at the end of a month is paid by the 15th of the next one."""
        amounts = {row["id"]: row["balance"] for row in posting.owed(self.db) if row["balance"] > 0}
        due = end + timedelta(days=15)
        while due.weekday() > 4 or due in self.free:
            due -= DAY
        if amounts:
            self.at(due, lambda day: posting.pay_owed(self.db, self.user, day, amounts, f"{end:%B} taxes and benefits"))

    def returns(self) -> None:
        """The quarters that are over were filed on time."""
        for number in (1, 2, 3, 4):
            quarter = quarters.read(self.db, self.year, number)
            filed = quarter.last + timedelta(days=24)
            if filed <= self.today:
                for form in quarters.forms(self.db, quarter, self.today):
                    quarters.mark_filed(self.db, self.user, quarter, form["form"], filed, f"SAMPLE-{self.year}Q{number}", self.today)

    # Accounting

    def journal(self, day: date, memo: str, *lines: tuple[str, int | Decimal]) -> None:
        def post(day: date) -> None:
            books.save(self.db, self.user, Header("journal", day, memo=memo), [Line(self.accounts[number], Decimal(amount)) for number, amount in lines])

        self.at(day, post)

    def plan_business(self) -> None:
        db = self.db
        self.accounts = {account.number: account.id for account in load_accounts(db).values()}
        self.bank = self.accounts["1000"]
        self.parties = {}
        for kind, group in (("customer", CUSTOMERS), ("vendor", VENDORS)):
            for number, (name, (terms, *_)) in enumerate(group.items()):
                email = f"accounts@{''.join(letter for letter in name.lower() if letter.isalpha())}.example"
                address = f"{100 + number * 25} Example Street\nBaltimore, MD 21202"
                self.parties[name] = parties.save(db, None, kind, name, email, f"555-01{80 + number}", address, terms)
        add_w9s(db, self.vault, self.parties, date(self.year, 1, 5))
        start = date(self.year, 1, 2)
        self.journal(start, "Owner's investment", ("1000", 260_000), ("3000", -260_000))
        self.journal(start, "Bank loan", ("1000", 150_000), ("2700", -150_000))
        self.journal(start + 4 * DAY, "Two service vans and tools", ("1500", 96_000), ("1000", -96_000))
        for month in range(12):
            first = date(self.year, month + 1, 1)
            end = add_months(first, 1) - DAY
            for number, (name, (_, amount, account, memo, days)) in enumerate(CUSTOMERS.items()):
                # The federal contract is the same every month.
                total = Decimal(amount * (100 if number == 0 else WOBBLE[(month + number * 5) % 12])) / 100
                self.at(first + (1 + number * 3) * DAY, self.document("invoice", name, account, memo, total, days))
            for number, (name, (_, amount, account, memo, days)) in enumerate(VENDORS.items()):
                steady = account in ("6200", "6800")
                total = Decimal(amount * (100 if steady else WOBBLE[(month + number * 7) % 12])) / 100
                self.at(first + (number * 3) * DAY, self.document("bill", name, account, memo, total, days))
            self.journal(end, "Depreciation", ("6950", 1_600), ("1550", -1_600))
            self.journal(end, "Loan payment", ("2700", 2_100), ("8000", 890), ("1000", -2_990))
            if month % 3 == 2:
                self.at(add_months(first, 1) + 18 * DAY, self.pay_sales_tax)
        self.journal(date(self.year, 7, 15), "Owner's draw", ("3100", 15_000), ("1000", -15_000))

    def document(self, kind: str, name: str, account: str, memo: str, total: Decimal, days: int) -> Callable:
        def post(day: date) -> None:
            header = Header(kind, day, self.parties[name], memo=memo, tax_rate=Decimal(TAXED.get(name, 0)))
            sold = {"quantity": Decimal(1), "rate": total} if kind == "invoice" else {}
            id = books.save(self.db, self.user, header, [Line(self.accounts[account], total, memo, **sold)])
            due = books.find(self.db, id)
            # One customer has paid only part of the newest invoices.
            behind = name == LATE and day > self.today - timedelta(days=120)
            amount = books.cents(due["total"] * (Decimal("0.4") if behind else 1))
            self.at(day + days * DAY, self.payment(kind, name, id, due["number"], amount))

        return post

    def payment(self, kind: str, name: str, id: int, number: int, amount: Decimal) -> Callable:
        def post(day: date) -> None:
            header = Header(books.PAID_BY[kind], day, self.parties[name], memo=f"For {books.label(kind, number)}")
            books.pay(self.db, self.user, header, self.bank, {id: amount})

        return post

    def pay_sales_tax(self, day: date) -> None:
        balance = -self.balances(day.replace(day=1) - DAY).get(self.accounts["2200"], Decimal(0))
        if balance > 0:
            lines = [Line(self.accounts["2200"], balance), Line(self.bank, -balance)]
            books.save(self.db, self.user, Header("journal", day, memo="Sales tax paid"), lines)

    def balances(self, last: date, first: date = date(2000, 1, 1)) -> dict[int, Decimal]:
        """What each account changed by between two days."""
        rows = self.db.execute(
            """
            SELECT account_id, sum(amount) AS amount FROM ledger_lines JOIN ledger_transactions ON ledger_transactions.id = transaction_id
            WHERE NOT voided AND day BETWEEN %s AND %s GROUP BY account_id
            """,
            (first, last),
        )
        return {row["account_id"]: row["amount"] for row in rows}

    def closed(self) -> int:
        """How many months of the year are over."""
        return 12 if self.today.year > self.year else self.today.month - 1

    def reconciliations(self) -> None:
        """The bank statements agree with the ledger. The newest one is still being compared, with a few differences."""
        for month in range(1, self.closed() + 1):
            first = date(self.year, month, 1)
            last = add_months(first, 1) - DAY
            if month < self.closed():
                rows = self.db.execute(
                    """
                    SELECT day, memo, amount FROM (
                        SELECT day, ledger_transactions.memo, sum(amount) AS amount FROM ledger_lines
                        JOIN ledger_transactions ON ledger_transactions.id = transaction_id
                        WHERE NOT voided AND account_id = %s AND day BETWEEN %s AND %s GROUP BY ledger_transactions.id
                    ) AS lines ORDER BY day
                    """,
                    (self.bank, first, last),
                )
                lines = [reconcile.StatementLine(row["day"], row["memo"], row["amount"]) for row in rows]
                closing = self.balances(last)[self.bank]
            else:
                lines, closing = reconcile.made_up(self.db, self.bank, first, last)
            id = reconcile.start(self.db, self.bank, first, last, closing, lines)
            if month < self.closed():
                # Amounts that are the same on the same day are matched one by one.
                self.match_rest(id)
                reconcile.finish(self.db, self.user, id)

    def match_rest(self, id: int) -> None:
        now = reconcile.details(self.db, id)
        left = list(now["only_in_ledger"])
        for line in now["only_on_statement"]:
            found = next(item for item in left if item["amount"] == line["amount"])
            left.remove(found)
            reconcile.match_lines(self.db, id, line["id"], [found["id"]])

    # Budget

    def budget(self) -> None:
        plan = Plan(self.db, self.db.execute("SELECT min(id) AS id FROM plans").fetchone()["id"])
        names = {item.name: item.id for item in plan.load_model().accounts.items.values()}
        add = {"weight": 1, "format": "money", "month_rule": "", "total_rule": "", "headline": False}
        names["Direct labor"] = setup.save_account(plan, None, name="Direct labor", parent_id=names["Cost of sales"], **add)
        for name in ("Office supplies", "Insurance", "Depreciation"):
            names[name] = setup.save_account(plan, None, name=name, parent_id=names["Operating expenses"], **add)
        unpaid = "Depreciation, which isn't paid"
        names[unpaid] = setup.save_account(plan, None, name=unpaid, parent_id=names["Cash from operations"], **add | {"statement": "cash"})
        rule = "([Salaries] + [Direct labor]) * [Payroll tax rate]"
        total = "[Payroll taxes] / ([Salaries] + [Direct labor])"
        model = plan.load_model().accounts.items
        for name, rules in (("Payroll taxes", {"month_rule": rule, "total_rule": ""}), ("Payroll tax rate", {"month_rule": "", "total_rule": total})):
            item = model[names[name]]
            setup.save_account(
                plan, item.id, name=name, parent_id=item.parent_id, weight=item.weight, format=item.format, headline=item.headline,
                statement=item.statement, **rules,
            )  # fmt: skip
        months = {month: self.actual(month) for month in range(1, self.closed() + 1)}
        versions = {version.kind: version for version in plan.load_versions().values()}
        actual = {(names[line], month): amount for month, lines in months.items() for line, amount in lines.items() if amount}
        plan.save(self.user, "Actuals from Accounting", versions["actual"], self.year, actual)
        budget, forecast = {}, {}
        once = {"Loans received", "Paid in by owners", "Paid out to owners", "Equipment bought"}
        for number, line in enumerate(sorted({line for lines in months.values() for line in lines})):
            amounts = [lines.get(line, Decimal(0)) for lines in months.values()]
            if line == "Payroll taxes":
                continue
            usual = sum(amounts, Decimal(0)) / len(amounts)
            for month in range(1, 13):
                if line in once:
                    planned = expected = months.get(month, {}).get(line, Decimal(0))
                else:
                    planned, expected = usual * WOBBLE[number % 12] / 101, usual
                # Plans are made in round numbers.
                budget[names[line], month] = round(planned, -2 if abs(usual) >= 3_000 else -1)
                forecast[names[line], month] = round(expected, -2 if abs(usual) >= 3_000 else -1)
        for month in range(1, 13):
            budget[names["Payroll tax rate"], month] = forecast[names["Payroll tax rate"], month] = Decimal("0.085")
        plan.save(self.user, f"Budget {self.year}", versions["budget"], self.year, budget)
        plan.save(self.user, f"Forecast {self.year}", versions["forecast"], self.year, forecast)
        plan.close_months(self.year, self.closed())

    def actual(self, month: int) -> dict[str, Decimal]:
        """What the ledger has for a month, by line of the plan."""
        first = date(self.year, month, 1)
        # What happened before the first month belongs to it.
        change = self.balances(add_months(first, 1) - DAY, first if month > 1 else date(2000, 1, 1))
        keys = {row["account_id"]: row["key"] for row in self.db.execute("SELECT * FROM pay_accounts")}
        lines: dict[str, Decimal] = {}

        def add(line: str, amount: Decimal) -> None:
            lines[line] = lines.get(line, Decimal(0)) + amount

        for id, account in load_accounts(self.db).items():
            amount, kind = change.get(id, Decimal(0)), keys.get(id, "").partition(":")[0]
            if not amount or account.type == "bank":
                continue
            if kind == "wages":
                add("Direct labor" if account.type == "cost_of_sales" else "Salaries", amount)
            elif kind in ("taxexp", "contribexp"):
                add("Payroll taxes" if kind == "taxexp" else "Benefits", amount)
            elif account.number in PLAN_LINES:
                line, sign = PLAN_LINES[account.number]
                add(line, sign * amount)
            elif account.number == "2700":
                add("Loans received", max(-amount, Decimal(0)) if month > 1 else Decimal(150_000))
                add("Loans paid back", max(amount, Decimal(0)) if month > 1 else amount + 150_000)
            else:
                # Everything else is a bill, a tax or pay that is owed.
                add("Increase in unpaid bills", -amount)
        return lines


# Which line of the plan an account goes to, and whether it counts the other way around.
PLAN_LINES = {
    "4000": ("Product sales", -1), "4100": ("Service revenue", -1), "5000": ("Materials", 1), "5100": ("Delivery and hosting", 1),
    "6200": ("Rent and utilities", 1), "6300": ("Software", 1), "6400": ("Advertising", 1), "6500": ("Travel", 1), "6600": ("Professional fees", 1),
    "6700": ("Office supplies", 1), "6800": ("Insurance", 1), "6950": ("Depreciation", 1), "8000": ("Interest paid", 1),
    "1100": ("Increase in unpaid customer invoices", 1), "1500": ("Equipment bought", 1), "1550": ("Depreciation, which isn't paid", -1),
    "3000": ("Paid in by owners", -1), "3100": ("Paid out to owners", 1),
}  # fmt: skip
