"""Registration, login and sessions.

Logging in takes two things: a passcode emailed each time, and the private key
emailed once at registration.
"""

import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from textwrap import dedent

from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg_pool import ConnectionPool

from .mail import Mailer
from .vault import Vault

EMAIL = re.compile(r"[^\s@,;<>\"]+@[^\s@,;<>\"]+\.[^\s@,;<>\"]+")
USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,29}")

# No 0, O, 1, I or L, which are easy to mix up.
LETTERS = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

PASSCODE_MINUTES = 10
PASSCODE_TRIES = 5
PASSCODES_PER_HOUR = 6
SECONDS_BETWEEN_PASSCODES = 30
REGISTRATIONS_PER_HOUR = 30
SESSION_DAYS = 7


class AccountError(Exception):
    """A problem to show to the person, in words they can act on."""


@dataclass(frozen=True)
class User:
    id: int
    email: str
    username: str | None
    is_admin: bool
    created_at: datetime


class Accounts:
    def __init__(self, pool: ConnectionPool, vault: Vault, mailer: Mailer) -> None:
        self._pool = pool
        self._vault = vault
        self._mailer = mailer

    @property
    def vault(self) -> Vault:
        return self._vault

    def register(self, email: str) -> None:
        """Create an account and email its private key.

        The answer is the same when the address already has an account, so this
        can't be used to find out who is registered. Its owner gets a note.
        """
        email = _clean(email)
        if len(email) > 254 or not EMAIL.fullmatch(email):
            raise AccountError("Enter an email address, such as name@example.com.")
        private_key = _new_private_key()
        # The email goes out before the account is saved, so a failed email
        # doesn't leave an account that nobody has the key to.
        with self._pool.connection() as db:
            recent = db.execute("SELECT count(*) AS n FROM users WHERE created_at > now() - interval '1 hour'")
            if recent.fetchone()["n"] >= REGISTRATIONS_PER_HOUR:
                raise AccountError("Too many new accounts right now. Try again in an hour.")
            created = db.execute(
                """
                INSERT INTO users (email_hash, email_encrypted, private_key_hash)
                VALUES (%s, %s, %s)
                ON CONFLICT (email_hash) DO NOTHING
                RETURNING id
                """,
                (self._vault.hash("email", email), self._vault.encrypt(email), self._key_hash(private_key)),
            ).fetchone()
            if created:
                self._mailer.send(email, "Your OrinWon private key", _welcome(private_key))
            else:
                self._remind(email)

    def send_passcode(self, account: str) -> None:
        """Email a passcode if the account exists. Never says whether it does."""
        with self._pool.connection() as db:
            user = self._find(db, account)
            if user:
                self._email_passcode(db, user)

    def log_in(self, account: str, passcode: str, private_key: str) -> str:
        """Check the passcode and private key, and return a new session token."""
        with self._pool.connection() as db:
            user = self._find(db, account)
            # Count the try before checking it, so parallel guesses all count.
            latest = user and db.execute(
                """
                UPDATE passcodes SET tries = tries + 1
                WHERE id = (SELECT id FROM passcodes WHERE user_id = %s ORDER BY id DESC LIMIT 1)
                  AND expires_at > now() AND tries < %s
                RETURNING id, passcode_hash
                """,
                (user["id"], PASSCODE_TRIES),
            ).fetchone()
            if latest:
                right_passcode = hmac.compare_digest(self._passcode_hash(user["id"], passcode), latest["passcode_hash"])
                right_key = hmac.compare_digest(self._key_hash(private_key), user["private_key_hash"])
                if right_passcode and right_key:
                    db.execute("UPDATE passcodes SET expires_at = now() WHERE id = %s", (latest["id"],))
                    return self._start_session(db, user["id"])
        raise AccountError("That passcode and private key don't match. Check both, or ask for a new passcode.")

    def log_out(self, token: str) -> None:
        with self._pool.connection() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = %s", (self._vault.hash("session", token),))

    def signed_in(self, token: str | None) -> User | None:
        if not token:
            return None
        with self._pool.connection() as db:
            row = db.execute(
                """
                SELECT users.*
                FROM sessions JOIN users ON users.id = sessions.user_id
                WHERE token_hash = %s AND expires_at > now()
                """,
                (self._vault.hash("session", token),),
            ).fetchone()
        return self._user(row) if row else None

    def set_username(self, user: User, username: str) -> None:
        username = _clean(username)
        if not USERNAME.fullmatch(username):
            raise AccountError("Use 3 to 30 letters, digits, dots, hyphens or underscores, starting with a letter or digit.")
        try:
            with self._pool.connection() as db:
                db.execute(
                    "UPDATE users SET username_hash = %s, username_encrypted = %s WHERE id = %s",
                    (self._vault.hash("username", username), self._vault.encrypt(username), user.id),
                )
        except UniqueViolation as error:
            raise AccountError("That username is taken. Try another.") from error

    # For admins

    def find_id(self, account: str) -> int | None:
        with self._pool.connection() as db:
            user = self._find(db, account)
        return user["id"] if user else None

    def everyone(self) -> list[User]:
        with self._pool.connection() as db:
            rows = db.execute("SELECT * FROM users").fetchall()
        return sorted((self._user(row) for row in rows), key=lambda user: user.email)

    def set_admin(self, user_id: int, is_admin: bool) -> None:
        with self._pool.connection() as db:
            db.execute("UPDATE users SET admin_fl = %s WHERE id = %s", ("Y" if is_admin else "N", user_id))

    def resend_passcode(self, user_id: int) -> None:
        with self._pool.connection() as db:
            if not self._email_passcode(db, self._get(db, user_id)):
                raise AccountError(
                    f"No passcode was sent. Each person can get one every {SECONDS_BETWEEN_PASSCODES} seconds, "
                    f"and up to {PASSCODES_PER_HOUR} an hour."
                )

    def replace_private_key(self, user_id: int) -> None:
        """Email a new private key and end every session."""
        with self._pool.connection() as db:
            user = self._get(db, user_id)
            private_key = _new_private_key()
            db.execute("UPDATE users SET private_key_hash = %s WHERE id = %s", (self._key_hash(private_key), user_id))
            db.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
            # Used up rather than deleted, so they still count towards the hourly limit.
            db.execute("UPDATE passcodes SET expires_at = now() WHERE user_id = %s", (user_id,))
            address = self._vault.decrypt(user["email_encrypted"])
            self._mailer.send(address, "Your new OrinWon private key", _replacement(private_key))

    def _user(self, row: dict) -> User:
        username = row["username_encrypted"]
        return User(
            id=row["id"],
            email=self._vault.decrypt(row["email_encrypted"]),
            username=self._vault.decrypt(username) if username else None,
            is_admin=row["admin_fl"] == "Y",
            created_at=row["created_at"],
        )

    def _get(self, db: Connection, user_id: int) -> dict:
        row = db.execute("SELECT id, email_encrypted FROM users WHERE id = %s", (user_id,)).fetchone()
        if not row:
            raise AccountError("That account no longer exists.")
        return row

    def _email_passcode(self, db: Connection, user: dict) -> bool:
        """Email a new passcode, which replaces the last one. False if it's too soon."""
        if not self._may_email(db, user["id"]):
            return False
        passcode = "".join(secrets.choice(LETTERS) for _ in range(6))
        db.execute("DELETE FROM passcodes WHERE sent_at < now() - interval '1 day'")
        db.execute(
            """
            INSERT INTO passcodes (user_id, passcode_hash, expires_at)
            VALUES (%s, %s, now() + make_interval(mins => %s))
            """,
            (user["id"], self._passcode_hash(user["id"], passcode), PASSCODE_MINUTES),
        )
        self._mailer.send(
            self._vault.decrypt(user["email_encrypted"]),
            f"{passcode} is your OrinWon passcode",
            f"Your passcode is {passcode}\n\nIt works once, for {PASSCODE_MINUTES} minutes. "
            "You'll also need your private key.\n\nIf you didn't try to log in, you can ignore this email.\n",
        )
        return True

    def _find(self, db: Connection, account: str) -> dict | None:
        """Look up by email address or username. Usernames can't contain @."""
        account = _clean(account)
        kind = "email" if "@" in account else "username"
        return db.execute(
            f"SELECT id, email_encrypted, private_key_hash FROM users WHERE {kind}_hash = %s",
            (self._vault.hash(kind, account),),
        ).fetchone()

    def _may_email(self, db: Connection, user_id: int) -> bool:
        # Locks the user, so simultaneous requests are counted one at a time.
        db.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (user_id,))
        row = db.execute(
            """
            SELECT count(*) AS sent, coalesce(max(sent_at) > now() - make_interval(secs => %s), false) AS too_soon
            FROM passcodes WHERE user_id = %s AND sent_at > now() - interval '1 hour'
            """,
            (SECONDS_BETWEEN_PASSCODES, user_id),
        ).fetchone()
        return row["sent"] < PASSCODES_PER_HOUR and not row["too_soon"]

    def _remind(self, email: str) -> None:
        self._mailer.send(
            email,
            "You already have an OrinWon account",
            "Someone tried to create an OrinWon account with this address, which already has one.\n\n"
            "If it was you, log in with the private key you received when you registered. "
            "If you've lost it, write to the administrator.\n",
        )

    def _start_session(self, db: Connection, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE expires_at < now()")
        db.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + make_interval(days => %s))",
            (self._vault.hash("session", token), user_id, SESSION_DAYS),
        )
        return token

    def _passcode_hash(self, user_id: int, passcode: str) -> bytes:
        return self._vault.hash("passcode", f"{user_id}:{_letters(passcode)}")

    def _key_hash(self, private_key: str) -> bytes:
        return self._vault.hash("private key", _letters(private_key))


def _clean(value: str) -> str:
    return value.strip().lower()


def _letters(value: str) -> str:
    """Ignore case, spaces and hyphens, which get lost when people copy codes."""
    return re.sub(r"[\s-]", "", value).upper()


def _new_private_key() -> str:
    """30 random characters (148 bits) in groups of five."""
    letters = "".join(secrets.choice(LETTERS) for _ in range(30))
    return "-".join(letters[i : i + 5] for i in range(0, 30, 5))


def _welcome(private_key: str) -> str:
    return dedent(f"""\
        Welcome to OrinWon. Your private key is:

        {private_key}

        Save it in a password manager now, then delete this email. You need it every
        time you log in, together with a passcode we email you.

        We send this key only once and can't look it up. If you lose it, write to the
        administrator, who can replace it.

        If you didn't create an account, you can ignore this email.
        """)


def _replacement(private_key: str) -> str:
    return dedent(f"""\
        The administrator replaced your OrinWon private key. The new one is:

        {private_key}

        Save it in a password manager now, then delete this email. Your old key no
        longer works, and you've been logged out everywhere.
        """)
