import json
import re
from http.cookies import SimpleCookie
from json import dumps, loads
from pathlib import Path
from urllib.parse import unquote, urlencode

import pytest
from pyodide.ffi import run_sync
from starlette.datastructures import Headers

from demo.browser import ask

from orinwon.accounts import Accounts
from orinwon.catalog import load_sections
from orinwon.config import Config
from orinwon.database import connect
from orinwon.mail import Mailer
from orinwon.main import create_app
from orinwon.vault import Vault

SAM = "sam@example.com"


def pytest_addoption(parser):
    parser.addoption("--part-of", help="2/3 runs the second of every three tests. web/scripts/test.mjs splits large files with it.")


def pytest_collection_modifyitems(config, items):
    if part := config.getoption("--part-of"):
        number, count = map(int, part.split("/"))
        items[:] = items[number - 1 :: count]


class Site:
    """Calls the website in the same thread, and keeps its cookies as a browser would."""

    def __init__(self, app):
        self.app, self.cookies = app, {}

    def request(self, method, url, *, params=None, json=None, content=b"", headers=None):
        sent = {name.lower(): value for name, value in (headers or {}).items()}
        if json is not None:
            content, sent["content-type"] = dumps(json).encode(), "application/json"
        if self.cookies:
            sent["cookie"] = "; ".join(f"{name}={value}" for name, value in self.cookies.items())
        path, _, query = url.partition("?")
        given = {name: value for name, value in (params or {}).items() if value is not None}
        query = "&".join(part for part in (query, urlencode(given, doseq=True)) if part)
        answer = run_sync(ask(self.app, method, f"{unquote(path)}?{query}", sent, bytes(content)))
        for name, value in answer.headers:
            for key, cookie in SimpleCookie(value if name == "set-cookie" else "").items():
                self.cookies.pop(key, None)
                if cookie.value:
                    self.cookies[key] = cookie.value
        return Response(answer)

    def get(self, url, **options):
        return self.request("GET", url, **options)

    def post(self, url, **options):
        return self.request("POST", url, **options)


class Response:
    def __init__(self, answer):
        self.status_code, self.content = answer.status, answer.body
        self.headers = Headers(raw=[(name.encode("latin-1"), value.encode("latin-1")) for name, value in answer.headers])

    @property
    def text(self):
        return self.content.decode()

    def json(self):
        return loads(self.content)


@pytest.fixture
def pool():
    with connect("") as pool:
        with pool.connection() as db:
            db.execute("TRUNCATE users CASCADE")
            db.execute("TRUNCATE plan_cells, plan_years, plan_ledger_links, pay_state_rates")
            db.execute("DELETE FROM plan_versions WHERE kind = 'scenario'")
            db.execute("DELETE FROM plans WHERE id <> 1")
            db.execute("DELETE FROM plan_accounts WHERE position > 40")  # Added by a test.
        yield pool


@pytest.fixture
def config(tmp_path):
    return Config("s" * 40, "test", 0, "admin@example.com", "", 587, "", "", "", tmp_path / "outbox")


@pytest.fixture
def accounts(pool, config):
    return Accounts(pool, Vault(config.secret), Mailer(config))


@pytest.fixture
def site(config, accounts, pool):
    return Site(create_app(config, accounts, load_sections(), pool))


@pytest.fixture
def inbox(config):
    """The emails sent so far, oldest first."""
    return lambda: [p.read_text() for p in sorted(Path(config.outbox).glob("*.txt"))]


def key_in(message: str) -> str:
    return re.search(r"^(\w{5}-){5}\w{5}$", message, re.M).group()


def passcode_in(message: str) -> str:
    return re.search(r"passcode is (\w{6})$", message, re.M).group(1)


# What most tests need someone who isn't an admin to have.
EVERYDAY = {
    "finance": "full",
    "finance/budget-and-forecast/setup": "read",
    "accounting": "full",
    "accounting/accounting-system/accounts": "read",
    "accounting/accounting-system/types": "read",
    "accounting/accounting-system/setup": "read",
    "payroll": "own",
    "travel": "own",
    "reporting": "full",
    "hr": "own",
}


def join_everyday(db) -> None:
    """Put everyone with a login in a group with everyday access."""
    group = db.execute(
        "INSERT INTO user_groups (name, access) VALUES ('Everyday', %s) ON CONFLICT (lower(name)) DO UPDATE SET access = excluded.access RETURNING id",
        (json.dumps(EVERYDAY),),
    ).fetchone()["id"]
    db.execute("INSERT INTO user_group_members (group_id, user_id) SELECT %s, id FROM users ON CONFLICT DO NOTHING", (group,))


@pytest.fixture
def sam(newcomer, pool):
    """Someone with everyday access. Returns their browser and key."""
    with pool.connection() as db:
        join_everyday(db)
    return newcomer


@pytest.fixture
def newcomer(site, inbox):
    """A browser that is logged in as sam@example.com, who is in no group yet. Returns it with the key."""
    site.post("/api/register", json={"email": SAM})
    key = key_in(inbox()[-1])
    site.post("/api/passcode", json={"account": SAM})
    form = {"account": SAM, "passcode": passcode_in(inbox()[-1]), "private_key": key}
    assert site.post("/api/login", json=form).status_code == 204
    return site, key
