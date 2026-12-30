"""The demo's server: OrinWon as it is, plus made-up data, two people to look around as, and an inbox.

web/src/demo/worker.ts calls `start` once and then `answer` for each request.
"""

import traceback
from http.cookies import SimpleCookie
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, Response
from psycopg_pool import ConnectionPool

from orinwon.accounts import Accounts
from orinwon.catalog import load_sections
from orinwon.config import Config
from orinwon.database import connect
from orinwon.mail import Mailer
from orinwon.main import COOKIE, create_app
from orinwon.pages import InputError
from orinwon.vault import Vault
from sections.payroll.engine import taxfile
from sections.reporting.tool import automatic

from . import example
from .browser import Answer, ask

# Not a secret. Everything it protects is made up and stays in the visitor's browser.
SECRET = "the OrinWon demo has nothing to keep secret"
PEOPLE = {
    "admin": ("grace.holloway@larkhaven.example", "grace"),
    "employee": ("owen.murphy@larkhaven.example", "owen"),
}


# The demo's own tables aren't data for reports.
automatic.OWN |= {"demo_emails", "demo_cookies", "demo_ready"}


class Inbox(Mailer):
    """Keeps every email for the visitor to read. Nothing is sent."""

    def __init__(self, config: Config, pool: ConnectionPool) -> None:
        super().__init__(config)
        self._pool = pool

    def send(self, to: str, subject: str, body: str) -> None:
        with self._pool.connection() as db:
            db.execute("INSERT INTO demo_emails (address, subject, body) VALUES (%s, %s, %s)", (to, subject, body))


class Demo:
    def __init__(self) -> None:
        self.pool = connect("")
        with self.pool.connection() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_emails (
                    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(),
                    address text NOT NULL, subject text NOT NULL, body text NOT NULL
                );
                -- Stands in for the cookies of the browser. A script can't set real ones that only a server reads.
                CREATE TABLE IF NOT EXISTS demo_cookies (name text PRIMARY KEY, value text NOT NULL);
                CREATE TABLE IF NOT EXISTS demo_ready (at timestamptz NOT NULL DEFAULT now());
                """
            )
        config = Config(SECRET, "", 0, PEOPLE["admin"][0], "", 0, "", "", "", None)
        self.vault = Vault(SECRET)
        self.accounts = Accounts(self.pool, self.vault, Inbox(config, self.pool))
        self.app = create_app(config, self.accounts, load_sections(), self.pool)
        self._add_routes(self.app)

    def _add_routes(self, app: FastAPI) -> None:
        @app.get("/demo/emails")
        def emails() -> list[dict]:
            with self.pool.connection() as db:
                return db.execute("SELECT * FROM demo_emails ORDER BY id DESC LIMIT 50").fetchall()

        @app.post("/demo/enter/{who}", status_code=204)
        def enter(who: str, response: Response) -> None:
            """Log in as one of the made-up people, without the passcode and private key."""
            if who not in PEOPLE:
                raise HTTPException(404, "There's nobody like that in the demo.")
            with self.pool.connection() as db:
                token = self.accounts._start_session(db, self.accounts.find_id(PEOPLE[who][0]))
            response.set_cookie(COOKIE, token)

    async def answer(self, method: str, url: str, headers: dict[str, str], body: bytes) -> Answer:
        path, mark, query = url.partition("?")
        with self.pool.connection() as db:
            cookies = {row["name"]: row["value"] for row in db.execute("SELECT * FROM demo_cookies")}
        if cookies:
            headers = headers | {"cookie": "; ".join(f"{name}={value}" for name, value in cookies.items())}
        try:
            answer = await ask(self.app, method, unquote(path) + mark + query, headers, body)
        except Exception:
            traceback.print_exc()
            return Answer(500, [], b"")
        for name, value in answer.headers:
            if name == "set-cookie":
                self._keep(value)
        answer.headers = [(name, value) for name, value in answer.headers if name != "set-cookie"]
        return answer

    def _keep(self, header: str) -> None:
        with self.pool.connection() as db:
            for name, cookie in SimpleCookie(header).items():
                db.execute("DELETE FROM demo_cookies WHERE name = %s", (name,))
                if cookie.value:
                    db.execute("INSERT INTO demo_cookies VALUES (%s, %s)", (name, cookie.value))

    def is_ready(self) -> bool:
        with self.pool.connection() as db:
            return bool(db.execute("SELECT 1 FROM demo_ready").fetchone())


def download(address: str) -> str:
    """Python can't open addresses in a browser, so the browser gets the tax data file for it."""
    from js import XMLHttpRequest

    request = XMLHttpRequest.new()
    request.open("GET", address, False)
    try:
        request.send()
    except Exception:
        raise InputError("The tax data file can't be reached. Check the internet connection, then try again.") from None
    if request.status != 200:
        raise InputError(taxfile.UNREADABLE)
    return request.responseText


async def start(tax_data: str = "") -> Demo:
    """Open the visitor's copy, adding the made-up data the first time. `tax_data` is where the tax data file is."""
    demo = Demo()
    if tax_data:
        demo.app.state.tax_data, taxfile.download = tax_data, download
    if not demo.is_ready():
        example.add(demo, PEOPLE)
        with demo.pool.connection() as db:
            db.execute("INSERT INTO demo_ready DEFAULT VALUES")
    return demo
