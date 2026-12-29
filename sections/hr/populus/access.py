"""The tabs of Populus that a user group can be given, and what each address needs."""

from orinwon.access import Level
from orinwon.pages import Area, Rule
from sections.payroll.engine.access import RULES as PAYROLL
from sections.payroll.engine.access import both

AREAS = {"people": Area("Overview, people and organization"), "setup": Area("Setup")}

RULES = [
    Rule("GET", "/choices", Level.OWN),
    Rule("*", "/mine(/.+)?", Level.OWN, ("hr/populus",)),
    Rule("GET", "/overview", Level.READ, ("people",)),
    *both("/people(/.+)?", "people"),
    # Someone's record names the location, grade and agreement they have.
    Rule("GET", "/setup", Level.READ, ("setup", "people")),
    Rule("POST", "/setup/.+", Level.FULL, ("setup",)),
    *PAYROLL,
]
