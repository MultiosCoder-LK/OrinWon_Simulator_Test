"""The made-up company of the sample data. Nobody in it exists.

Social Security numbers start with 900, which is never given out. Phone numbers have 555-01, and
addresses end in .example or @example.com. Those are set aside for examples.
"""

from dataclasses import dataclass, field
from datetime import time

NAME = "Larkhaven Field Services (sample)"
EIN = "00-1234567"  # No real number starts with 00.
ADDRESS = "400 Sample Harbor Road\nBaltimore, MD 21201"
# What the company pays into each state's unemployment insurance, in percent.
UNEMPLOYMENT = {"MD": "2.6", "VA": "2.5", "PA": "3.822", "TX": "2.7"}

LABOR = {"office": ("100", "Office", False), "federal": ("200", "Federal contract", True), "hvac": ("300", "HVAC service", True), "sales": ("400", "Sales", False)}
LOCATIONS = {
    "hq": ("Baltimore office", "400 Sample Harbor Road\nBaltimore, MD 21201", "MD"),
    "base": ("Fort Sample", "1 Example Gate\nArlington, VA 22202", "VA"),
    "shop": ("Philadelphia shop", "88 Example Mill Street\nPhiladelphia, PA 19134", "PA"),
    "home": ("Works from home", "", ""),
}
GRADES = {
    "G1": ("Entry", 33_000, 48_000), "G2": ("Skilled", 44_000, 70_000), "G3": ("Senior", 60_000, 92_000),
    "G4": ("Manager", 78_000, 120_000), "G5": ("Director", 110_000, 155_000), "G6": ("Executive", 150_000, 230_000),
}  # fmt: skip
UNION = ("Example Building Trades", "Local 000 (sample)")
# Kind, how it pays, how much, whose agreement, and which hours.
PAY_TYPES = {
    "Night differential": ("shift", "amount", "2.50", "union", {"automatic": True, "from_time": time(18), "to_time": time(6)}),
    "Saturday pay": ("weekend", "times", "1.5", "union", {"automatic": True, "weekdays": (5,)}),
    "Holiday double pay": ("double", "times", "2", "union", {}),
    "Hazard pay": ("hazard", "percent", "8", "sca", {}),
}
SCA = ("Fort Sample custodial and maintenance", "2015-0000 (sample)", "5.55")


@dataclass(frozen=True)
class Employee:
    key: str
    name: str
    title: str
    place: str
    labor: str
    kind: str
    # The pay when they were hired, then raises: (date, pay, reason).
    pay: str
    hired: str
    manager: str = ""
    raises: tuple = ()
    # An earlier job: (title, day of the promotion, reason).
    before: tuple = ()
    grade: str = "G2"
    hours: int = 40
    worker: str = "regular"
    union: bool = False
    # The occupation in the wage determination, and its lowest wage.
    sca: tuple = ()
    exempt: bool = False
    preferred: str = ""
    born: str = ""
    home: tuple = ()
    w4: dict = field(default_factory=dict)
    medical: str = ""
    retirement: str = ""
    contact: tuple = ()
    dependents: tuple = ()
    credentials: tuple = ()
    ended: tuple = ()
    i9: bool = True


BALTIMORE = ["md-baltimore-city"]
PHILADELPHIA = ["pa-philadelphia"]
STAFF = [
    Employee(
        "grace", "Grace Holloway", "Chief Executive Officer", "hq", "office", "salary", "168000", "2016-03-14",
        raises=(("2024-01-08", "178000", "Yearly raise"), ("2026-01-19", "185000", "Yearly raise")), grade="G6", exempt=True, born="1971-08-02",
        home=("12 Example Terrace", "Baltimore", "MD", "21210"), w4={"filing": "joint", "places": BALTIMORE}, medical="Family", retirement="8",
        contact=("Peter Holloway", "Spouse"), dependents=(("Peter Holloway", "Spouse", "1970-05-11"), ("Ivy Holloway", "Child", "2010-02-20")),
        credentials=(("education", "MBA", "Example State University", "1999-05-15", ""),),
    ),
    Employee(
        "marcus", "Marcus Bell", "Director of Operations", "hq", "office", "salary", "104000", "2018-06-04", "grace",
        raises=(("2022-01-10", "121000", "Promotion"), ("2026-01-19", "128000", "Yearly raise")), before=("Operations Manager", "2022-01-10", "Promotion"),
        grade="G5", exempt=True, born="1980-11-23", home=("77 Example Orchard Lane", "Baltimore", "MD", "21230"),
        w4={"filing": "joint", "two_jobs": True, "places": BALTIMORE}, medical="Employee and children", retirement="6", contact=("Dana Bell", "Spouse"),
        dependents=(("Miles Bell", "Child", "2014-09-03"),), credentials=(("certification", "Project Management Professional", "Example Institute", "2021-04-12", "2027-04-12"),),
    ),
    Employee(
        "priya", "Priya Raman", "Controller", "hq", "office", "salary", "112000", "2020-09-08", "grace",
        raises=(("2025-01-06", "118000", "Yearly raise"),), grade="G5", exempt=True, born="1985-01-17", home=("5 Example Quay", "Baltimore", "MD", "21224"),
        w4={"places": BALTIMORE}, medical="Employee only", retirement="10", contact=("Asha Raman", "Sister"),
        credentials=(("license", "Certified Public Accountant", "Example Board of Accountancy", "2012-07-01", "2027-06-30"),),
    ),
    Employee(
        "hannah", "Hannah Fischer", "HR Manager", "hq", "office", "salary", "79000", "2021-02-16", "grace",
        raises=(("2024-01-08", "83000", "Yearly raise"), ("2026-01-19", "86000", "Yearly raise")), grade="G4", exempt=True, born="1988-06-30",
        home=("310 Example Mews", "Towson", "MD", "21204"), w4={"filing": "head", "credits": "2200", "places": ["md-baltimore"]},
        medical="Employee and children", retirement="5", contact=("Klaus Fischer", "Father"), dependents=(("Nora Fischer", "Child", "2017-12-01"),),
        credentials=(("certification", "HR Certified Professional", "Example HR Society", "2023-03-01", "SOON"),),
    ),
    Employee(
        "owen", "Owen Murphy", "Payroll and Payables Specialist", "hq", "office", "hourly", "27.50", "2022-08-22", "priya",
        raises=(("2024-08-26", "29.00", "Yearly raise"), ("2026-03-02", "30.25", "Yearly raise")), born="1993-04-09", home=("18 Example Row", "Baltimore", "MD", "21218"),
        w4={"places": BALTIMORE}, medical="Employee only", retirement="5", contact=("Clare Murphy", "Mother"),
    ),
    Employee(
        "sofia", "Sofia Alvarez", "Office Assistant", "hq", "office", "hourly", "21.00", "2025-05-12", "hannah", grade="G1", hours=20, preferred="Sofi",
        born="2002-10-14", home=("902 Example Avenue", "Baltimore", "MD", "21211"), w4={"places": BALTIMORE}, contact=("Elena Alvarez", "Mother"),
    ),
    Employee(
        "rachel", "Rachel Kim", "Account Executive", "home", "sales", "salary", "78000", "2023-10-02", "grace",
        raises=(("2025-01-06", "82000", "Yearly raise"),), grade="G3", exempt=True, born="1990-03-28", home=("41 Example Prairie Drive", "Austin", "TX", "78704"),
        w4={"filing": "joint"}, medical="Employee and spouse", retirement="4", contact=("Jun Kim", "Spouse"), dependents=(("Jun Kim", "Spouse", "1989-12-19"),),
    ),
    Employee(
        "luis", "Luis Ortega", "Site Supervisor", "base", "federal", "salary", "71000", "2019-04-01", "marcus",
        raises=(("2023-01-09", "75000", "Yearly raise"), ("2026-01-19", "78500", "Yearly raise")), before=("Lead Custodian", "2021-07-12", "Promotion"),
        grade="G4", exempt=True, born="1979-02-08", home=("2200 Example Pike", "Arlington", "VA", "22204"), w4={"filing": "joint", "credits": "4400"},
        medical="Family", retirement="5", contact=("Marta Ortega", "Spouse"),
        dependents=(("Marta Ortega", "Spouse", "1981-07-21"), ("Diego Ortega", "Child", "2012-04-04"), ("Ana Ortega", "Child", "2015-11-16")),
        credentials=(("training", "OSHA 30-hour, general industry", "Example Safety Council", "2024-02-20", ""),),
    ),
    Employee(
        "samuel", "Samuel Okafor", "General Maintenance Worker", "base", "federal", "hourly", "27.80", "2021-11-15", "luis",
        raises=(("2025-10-06", "29.40", "New wage determination"),), sca=("23370 General Maintenance Worker", "29.40"), born="1986-09-12",
        home=("63 Example Court", "Alexandria", "VA", "22301"), w4={"filing": "joint"}, medical="Employee and spouse", retirement="4", contact=("Ngozi Okafor", "Spouse"),
        credentials=(("certification", "EPA Section 608, universal", "Example Testing", "2022-01-18", ""),),
    ),
    Employee(
        "tanya", "Tanya Brooks", "Custodian", "base", "federal", "hourly", "17.60", "2024-03-18", "luis",
        raises=(("2025-10-06", "18.90", "New wage determination"),), grade="G1", sca=("11150 Janitor", "18.90"), born="1997-01-05",
        home=("7 Example Walk", "Arlington", "VA", "22206"), w4={"filing": "head", "credits": "2200"}, medical="Employee and children",
        contact=("Loretta Brooks", "Mother"), dependents=(("Jayla Brooks", "Child", "2019-08-25"),),
    ),
    # Paid less than the wage determination asks for, and without a Form I-9, so that Populus has something to point at.
    Employee(
        "mei", "Mei Lin Chu", "Custodian", "base", "federal", "hourly", "18.50", "2026-02-02", "luis", grade="G1", hours=25,
        sca=("11150 Janitor", "18.90"), born="1968-12-11", home=("150 Example Street", "Arlington", "VA", "22203"), contact=("Wei Chu", "Son"), i9=False,
    ),
    Employee(
        "joe", "Joe Kowalski", "Shop Foreman", "shop", "hvac", "hourly", "36.00", "2017-01-09", "marcus",
        raises=(("2024-05-06", "39.25", "Union contract"), ("2026-05-04", "41.00", "Union contract")), before=("HVAC Mechanic", "2020-05-04", "Promotion"),
        grade="G3", union=True, born="1974-05-19", home=("33 Example Mill Street", "Philadelphia", "PA", "19125"), w4={"filing": "joint", "places": PHILADELPHIA},
        medical="Family", retirement="6", contact=("Barb Kowalski", "Spouse"), dependents=(("Barb Kowalski", "Spouse", "1976-03-02"),),
        credentials=(("license", "Master HVAC contractor", "Example Licensing Office", "2019-03-10", "2027-03-09"),),
    ),
    Employee(
        "denise", "Denise Carter", "HVAC Mechanic", "shop", "hvac", "hourly", "33.50", "2022-05-23", "joe",
        raises=(("2024-05-06", "35.00", "Union contract"), ("2026-05-04", "36.50", "Union contract")), grade="G3", union=True, born="1989-10-27",
        home=("610 Example Avenue", "Philadelphia", "PA", "19147"), w4={"places": PHILADELPHIA}, medical="Employee only", retirement="7", contact=("Ray Carter", "Brother"),
        credentials=(("certification", "EPA Section 608, universal", "Example Testing", "2018-06-02", ""), ("license", "Driver's license, class C", "Example Motor Vehicles", "2022-12-01", "PAST")),
    ),
    Employee(
        "tyrell", "Tyrell Jackson", "HVAC Apprentice", "shop", "hvac", "hourly", "22.00", "2026-03-16", "joe",
        raises=(("2026-09-21", "23.50", "Second step of the apprenticeship"),), union=True, born="2004-07-07",
        home=("28 Example Place", "Philadelphia", "PA", "19143"), w4={"places": PHILADELPHIA}, medical="Employee only", contact=("Yvonne Jackson", "Mother"),
    ),
    Employee(
        "kevin", "Kevin Doyle", "Custodian", "base", "federal", "hourly", "18.90", "2024-10-07", "luis", grade="G1", sca=("11150 Janitor", "18.90"),
        born="1995-02-13", home=("81 Example Street", "Arlington", "VA", "22209"), medical="Employee only", contact=("Sean Doyle", "Father"),
        ended=("2026-08-14", "voluntary", "Moved to another state", True),
    ),
    Employee(
        "nadia", "Nadia Haddad", "Marketing Intern", "hq", "sales", "hourly", "20.00", "2026-06-01", "rachel", grade="G1", hours=30, worker="intern",
        born="2005-04-22", home=("14 Example Hall", "Baltimore", "MD", "21218"), w4={"places": BALTIMORE}, contact=("Omar Haddad", "Father"),
        ended=("2026-08-21", "other", "The internship ended", True),
    ),
]  # fmt: skip

# Days off: whose, first day, how many workdays, code. Those of a holiday or a weekend are left out.
LEAVE = [
    ("grace", "03-23", 5, "PTO"), ("marcus", "07-06", 5, "PTO"), ("priya", "08-10", 5, "PTO"), ("hannah", "04-13", 3, "PTO"), ("hannah", "10-05", 2, "SICK"),
    ("owen", "06-22", 5, "PTO"), ("owen", "02-10", 1, "SICK"), ("rachel", "09-14", 5, "PTO"), ("luis", "07-20", 5, "PTO"), ("luis", "11-27", 1, "PTO"),
    ("samuel", "05-11", 4, "PTO"), ("samuel", "09-29", 2, "SICK"), ("tanya", "04-07", 2, "SICK"), ("tanya", "08-03", 3, "PTO"), ("joe", "07-13", 5, "PTO"),
    ("joe", "11-30", 3, "PTO"), ("denise", "08-24", 4, "PTO"), ("denise", "03-03", 1, "SICK"), ("tyrell", "11-09", 1, "SICK"), ("kevin", "06-08", 2, "PTO"),
    ("mei", "10-20", 1, "SICK"), ("sofia", "05-26", 2, "PTO"),
]  # fmt: skip

# What the medical plan costs per paycheck: the employee's part and the company's.
MEDICAL = [("Employee only", 62, 238), ("Employee and spouse", 148, 452), ("Employee and children", 131, 419), ("Family", 214, 636)]

# Customers: terms, what they buy each month, the account, what for, days until they pay.
CUSTOMERS = {
    "Fort Sample Facilities Office": (30, 64_000, "4100", "Custodial and maintenance contract", 27),
    "Quayside Medical Center": (30, 29_500, "4100", "HVAC maintenance plan", 33),
    "Tidewater School District": (45, 25_800, "4100", "HVAC maintenance plan", 43),
    "Penrose Hotel Group": (30, 19_600, "4000", "Air handlers and parts", 29),
    "Larkspur Apartments": (30, 14_900, "4100", "HVAC maintenance plan", 21),
    "Ironbridge Brewing Co.": (15, 9_800, "4000", "Chiller parts", 38),
}
# One pays sales tax, and one is always behind.
TAXED = {"Ironbridge Brewing Co.": "6"}
LATE = "Ironbridge Brewing Co."
# Vendors: terms, what they bill each month, the account, what for, days until they are paid.
VENDORS = {
    "Harbor Example Properties": (10, 9_400, "6200", "Office and shop rent", 7),
    "Example HVAC Supply": (30, 17_200, "5000", "Equipment and parts", 28),
    "Sample Freight Lines": (30, 2_150, "5100", "Delivery to job sites", 24),
    "Cloudline Example Hosting": (15, 1_980, "6300", "Software and hosting", 12),
    "Brightside Example Media": (30, 2_300, "6400", "Online campaign", 27),
    "Example Fleet Fuel": (15, 3_250, "6500", "Fuel and tolls", 13),
    "Fielding Sample CPAs": (30, 1_450, "6600", "Accounting advice", 25),
    "Desk and Paper Example Co.": (30, 560, "6700", "Office supplies", 20),
    "Example Mutual Insurance": (15, 4_100, "6800", "Business insurance", 10),
}

# What their W-9s say: what they are paid for, the kind of business, and whether there is a number yet.
W9S = {
    "Harbor Example Properties": ("rents", "partnership", True),
    "Example HVAC Supply": ("none", "c_corporation", True),
    "Sample Freight Lines": ("none", "c_corporation", True),
    "Cloudline Example Hosting": ("services", "c_corporation", True),
    "Brightside Example Media": ("services", "individual", True),
    "Example Fleet Fuel": ("none", "c_corporation", True),
    "Fielding Sample CPAs": ("services", "partnership", True),
    "Desk and Paper Example Co.": ("none", "s_corporation", True),
    "Example Mutual Insurance": ("services", "", False),
}
