"""Settings, read from the .env file in the project folder."""

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The tax data file that every copy of OrinWon can read. See sections/payroll/engine/taxfile.py.
TAX_DATA = "https://multioscoder-lk.github.io/OrinWon_Simulator_Test/tax-data.json"


@dataclass(frozen=True)
class Config:
    secret: str
    database_password: str
    database_port: int
    admin_email: str
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    mail_from: str
    outbox: Path
    tax_data: str = TAX_DATA

    @property
    def email_ready(self) -> bool:
        return bool(self.smtp_host)

    @property
    def is_gmail(self) -> bool:
        return self.smtp_host.lower() == "smtp.gmail.com"


def load_config(root: Path = ROOT) -> Config:
    path = root / ".env"
    if not path.exists():
        _create(path, root / ".env.example")
    values = _read(path)
    if len(values.get("ORINWON_SECRET", "")) < 32 or not values.get("DATABASE_PASSWORD"):
        raise SystemExit("ORINWON_SECRET or DATABASE_PASSWORD is missing from .env. Put the original values back.")
    smtp_password = values.get("SMTP_PASSWORD", "")
    if values.get("SMTP_HOST", "").lower() == "smtp.gmail.com":
        # Google shows app passwords with spaces that aren't part of them.
        smtp_password = "".join(smtp_password.split())
    return Config(
        secret=values["ORINWON_SECRET"],
        database_password=values["DATABASE_PASSWORD"],
        database_port=int(values.get("DATABASE_PORT") or 5433),
        admin_email=values.get("ADMIN_EMAIL", ""),
        smtp_host=values.get("SMTP_HOST", ""),
        smtp_port=int(values.get("SMTP_PORT") or 587),
        smtp_username=values.get("SMTP_USERNAME", ""),
        smtp_password=smtp_password,
        mail_from=values.get("MAIL_FROM") or values.get("SMTP_USERNAME", ""),
        outbox=root / "outbox",
        tax_data=values.get("TAX_DATA_URL") or TAX_DATA,
    )


def _create(path: Path, example: Path) -> None:
    if (path.parent / "database" / "data").exists():
        raise SystemExit("The database exists but .env is missing. Put the original .env back before starting.")
    text = example.read_text("utf-8")
    for name in ("ORINWON_SECRET", "DATABASE_PASSWORD"):
        text = text.replace(f"{name}=\n", f"{name}={secrets.token_urlsafe(32)}\n")
    # Readable by you only, from the moment it exists.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(text)


def _read(path: Path) -> dict[str, str]:
    lines = (line.strip() for line in path.read_text("utf-8").splitlines())
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    return {name.strip(): value.strip().strip("\"'") for name, value in pairs}
