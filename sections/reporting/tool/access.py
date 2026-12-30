"""The tabs that a user group can be given, and what each address needs."""

from orinwon.access import Level
from orinwon.pages import Area, Rule

AREAS = {
    "reports": Area("Reports"),
    "fields": Area("Custom fields and functions"),
}

RULES = [
    # Which data someone gets isn't decided here. Every table asks for the tabs that it comes from: see catalog.py.
    Rule("GET", "/(model|reports|reports/.+)", Level.READ, ("reports", "fields")),
    Rule("POST", "/(query|values|export)", Level.READ, ("reports", "fields")),
    Rule("POST", "/reports(/.+)?", Level.FULL, ("reports",)),
    Rule("GET", "/fields/.+", Level.READ, ("fields",)),
    Rule("POST", "/check", Level.READ, ("fields",)),
    Rule("POST", "/fields(/.+)?", Level.FULL, ("fields",)),
]
