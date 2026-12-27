import logging
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage

from .config import Config

log = logging.getLogger(__name__)


class MailError(Exception):
    pass


class LoginRefused(Exception):
    """The mail server didn't accept the username and password in .env."""


class Mailer:
    """Sends email, or saves it in the outbox folder while email isn't set up."""

    def __init__(self, config: Config) -> None:
        self._config = config

    def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["To"] = to
        message["From"] = self._config.mail_from or "OrinWon <orinwon@localhost>"
        message["Subject"] = subject
        message.set_content(body)
        if self._config.email_ready:
            self._deliver(message)
        else:
            self._config.outbox.mkdir(mode=0o700, exist_ok=True)
            name = f"{datetime.now():%Y-%m-%d %H.%M.%S.%f} {subject}.txt"
            (self._config.outbox / name).write_text(f"To: {to}\nSubject: {subject}\n\n{body}", "utf-8")

    def _deliver(self, message: EmailMessage) -> None:
        config = self._config
        secure = ssl.create_default_context()
        try:
            if config.smtp_port == 465:
                server = smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, timeout=15, context=secure)
            else:
                server = smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=15)
            with server:
                if config.smtp_port != 465:
                    server.starttls(context=secure)
                if config.smtp_username:
                    self._log_in(server)
                server.send_message(message)
        except (OSError, LoginRefused, smtplib.SMTPException) as error:
            log.error("Email wasn't sent: %s", error)
            raise MailError("The email couldn't be sent. Try again in a few minutes.") from error

    def _log_in(self, server: smtplib.SMTP) -> None:
        # smtplib's own login() tries a second method after a refusal. Gmail
        # hangs up at that point, which hides the reason, so try only one.
        server.user = self._config.smtp_username
        server.password = self._config.smtp_password
        server.ehlo_or_helo_if_needed()
        methods = server.esmtp_features.get("auth", "").upper().split()
        try:
            if "PLAIN" in methods:
                server.auth("PLAIN", server.auth_plain)
            else:
                server.auth("LOGIN", server.auth_login)
        except (smtplib.SMTPAuthenticationError, smtplib.SMTPServerDisconnected, UnicodeEncodeError) as error:
            raise LoginRefused(self._refusal()) from error

    def _refusal(self) -> str:
        message = "The mail server refused SMTP_USERNAME and SMTP_PASSWORD in .env."
        if self._config.is_gmail:
            message += (
                " Gmail needs an app password, not the password you sign in with. Turn on 2-Step Verification,"
                " then create one at https://myaccount.google.com/apppasswords"
            )
        return message
