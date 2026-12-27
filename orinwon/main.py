from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from .accounts import SESSION_DAYS, AccountError, Accounts, User
from .config import Config
from .mail import MailError
from .pages import InputError, Page, Section

WEB = Path(__file__).resolve().parents[1] / "web" / "dist"
COOKIE = "orinwon_session"

Short = Annotated[str, Field(max_length=300)]
SessionCookie = Annotated[str | None, Cookie(alias=COOKIE)]


class Registration(BaseModel):
    email: Short


class PasscodeRequest(BaseModel):
    account: Short


class Login(BaseModel):
    account: Short
    passcode: Short
    private_key: Short


class Username(BaseModel):
    username: Short


def create_app(config: Config, accounts: Accounts, sections: dict[str, Section], pool: ConnectionPool) -> FastAPI:
    app = FastAPI(title="OrinWon", docs_url=None, redoc_url=None, openapi_url=None)
    # For pages that show who did something.
    app.state.accounts = accounts
    # For pages that keep something encrypted.
    app.state.vault = accounts.vault

    def signed_in(token: SessionCookie = None) -> User:
        user = accounts.signed_in(token)
        if user is None:
            raise HTTPException(401, "Log in first.")
        return user

    SignedIn = Annotated[User, Depends(signed_in)]

    def admin_only(user: SignedIn) -> None:
        if not user.is_admin:
            raise HTTPException(403, "Only admins can do this.")

    @app.exception_handler(AccountError)
    @app.exception_handler(InputError)
    def explain(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 400)

    @app.exception_handler(MailError)
    def explain_mail(_: Request, error: MailError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 503)

    # Logging in

    @app.get("/api/session")
    def session(token: SessionCookie = None) -> dict:
        user = accounts.signed_in(token)
        return {
            "user": user and {"email": user.email, "username": user.username, "is_admin": user.is_admin},
            "admin_email": config.admin_email,
            "email_ready": config.email_ready,
        }

    @app.post("/api/register", status_code=204)
    def register(form: Registration) -> None:
        accounts.register(form.email)

    @app.post("/api/passcode", status_code=204)
    def send_passcode(form: PasscodeRequest) -> None:
        accounts.send_passcode(form.account)

    @app.post("/api/login", status_code=204)
    def log_in(form: Login, request: Request, response: Response) -> None:
        response.set_cookie(
            COOKIE,
            accounts.log_in(form.account, form.passcode, form.private_key),
            max_age=SESSION_DAYS * 24 * 60 * 60,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
        )

    @app.post("/api/logout", status_code=204)
    def log_out(response: Response, token: SessionCookie = None) -> None:
        if token:
            accounts.log_out(token)
        response.delete_cookie(COOKIE)

    @app.post("/api/username", status_code=204)
    def set_username(form: Username, user: SignedIn) -> None:
        accounts.set_username(user, form.username)

    # The admin page

    admin = APIRouter(prefix="/api/admin/users", dependencies=[Depends(admin_only)])

    @admin.get("")
    def list_users() -> list[User]:
        return accounts.everyone()

    @admin.post("/{user_id}/passcode", status_code=204)
    def resend_passcode(user_id: int) -> None:
        accounts.resend_passcode(user_id)

    @admin.post("/{user_id}/private-key", status_code=204)
    def replace_private_key(user_id: int) -> None:
        accounts.replace_private_key(user_id)

    app.include_router(admin)

    # Sections and their pages, for people who are logged in

    private = APIRouter(prefix="/api/sections", dependencies=[Depends(signed_in)])

    @private.get("")
    def list_sections() -> list[dict]:
        return [
            {
                "slug": slug,
                "name": section.name,
                "summary": section.summary,
                "icon": section.icon,
                "pages": [
                    {
                        "slug": page.slug,
                        "name": page.name,
                        "summary": page.summary,
                        "tags": page.tags,
                        "ready": page.ready,
                        "screen": page.screen,
                    }
                    for page in section.pages.values()
                ],
            }
            for slug, section in sections.items()
        ]

    def find_page(section: str, page: str) -> Page:
        found = sections[section].pages.get(page) if section in sections else None
        if found is None or found.run is None:
            raise HTTPException(404, "There's no page here.")
        return found

    @private.get("/{section}/{page}")
    def get_fields(section: str, page: str) -> list[dict]:
        return [{"name": name} | item.describe() for name, item in find_page(section, page).fields.items()]

    @private.post("/{section}/{page}")
    def run_page(section: str, page: str, typed: dict[str, str]) -> list[dict]:
        return find_page(section, page).answer(typed)

    for slug, section in sections.items():
        for page in section.pages.values():
            if page.routes:
                private.include_router(page.routes(pool, signed_in), prefix=f"/{slug}/{page.slug}")

    app.include_router(private)

    @app.get("/api/{path:path}")
    def unknown(path: str) -> None:
        raise HTTPException(404, "Not found.")

    if WEB.is_dir():
        app.mount("/assets", StaticFiles(directory=WEB / "assets"))
        app.mount("/fonts", StaticFiles(directory=WEB / "fonts"))

        @app.get("/icon.svg")
        def icon() -> FileResponse:
            return FileResponse(WEB / "icon.svg")

        @app.get("/{path:path}")
        def web_page(path: str) -> FileResponse:
            # The browser app decides what to show for each address.
            return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    return app
