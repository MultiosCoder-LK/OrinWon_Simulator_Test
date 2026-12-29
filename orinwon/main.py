from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from .access import Access, Groups, Level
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


class GroupForm(BaseModel):
    name: Short
    summary: Short = ""
    access: Annotated[dict[Short, Short], Field(max_length=1000)]
    members: Annotated[list[Short], Field(max_length=10_000)]


def create_app(config: Config, accounts: Accounts, sections: dict[str, Section], pool: ConnectionPool) -> FastAPI:
    app = FastAPI(title="OrinWon", docs_url=None, redoc_url=None, openapi_url=None)
    # For pages that show who did something.
    app.state.accounts = accounts
    # For pages that keep something encrypted.
    app.state.vault = accounts.vault
    # Where payroll finds published tax figures.
    app.state.tax_data = config.tax_data

    groups = Groups(pool, sections)

    def signed_in(token: SessionCookie = None) -> User:
        user = accounts.signed_in(token)
        if user is None:
            raise HTTPException(401, "Log in first.")
        return user

    SignedIn = Annotated[User, Depends(signed_in)]

    def access_of(user: SignedIn) -> Access:
        return groups.access_of(user)

    Accessing = Annotated[Access, Depends(access_of)]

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

    group_routes = APIRouter(prefix="/api/admin/groups", dependencies=[Depends(admin_only)])

    @group_routes.get("")
    def list_groups() -> dict:
        return groups.everything(accounts.everyone())

    @group_routes.post("")
    def add_group(form: GroupForm) -> dict:
        return {"id": groups.save(None, **form.model_dump())}

    @group_routes.post("/{group_id}")
    def save_group(group_id: int, form: GroupForm) -> dict:
        return {"id": groups.save(group_id, **form.model_dump())}

    @group_routes.post("/{group_id}/delete", status_code=204)
    def delete_group(group_id: int) -> None:
        groups.delete(group_id)

    app.include_router(group_routes)

    # Sections and their pages, for people who are logged in

    private = APIRouter(prefix="/api/sections", dependencies=[Depends(signed_in)])

    @private.get("")
    def list_sections(access: Accessing) -> list[dict]:
        """What this person can open, and how much they can do there."""
        found = []
        for slug, section in sections.items():
            allowed = [(page, access.page(slug, page)) for page in section.pages.values()]
            pages = [
                {
                    "slug": page.slug,
                    "name": page.name,
                    "summary": page.summary,
                    "tags": page.tags,
                    "ready": page.ready,
                    "screen": page.screen,
                    "level": here.level().name.lower(),
                    "areas": {area: here.level(area).name.lower() for area in page.areas},
                }
                for page, here in allowed
                if here.best() > Level.NONE
            ]
            if pages or (not section.pages and access.level(slug) > Level.NONE):
                details = {"slug": slug, "name": section.name, "summary": section.summary, "icon": section.icon}
                found.append(details | {"pages": pages})
        return found

    def find_page(section: str, page: str, access: Access) -> Page:
        found = sections[section].pages.get(page) if section in sections else None
        if found is None or found.run is None:
            raise HTTPException(404, "There's no page here.")
        # Running one changes nothing, so reading is enough.
        access.page(section, found).need(Level.READ)
        return found

    @private.get("/{section}/{page}")
    def get_fields(section: str, page: str, access: Accessing) -> list[dict]:
        return [{"name": name} | item.describe() for name, item in find_page(section, page, access).fields.items()]

    @private.post("/{section}/{page}")
    def run_page(section: str, page: str, typed: dict[str, str], access: Accessing) -> list[dict]:
        return find_page(section, page, access).answer(typed)

    def gate(section: str, page: Page, start: str) -> Callable:
        """Checks every call to an application against its rules, before anything else happens."""

        def check(request: Request, access: Accessing) -> None:
            request.state.access = access.page(section, page)
            request.state.access.check(request.method, request.scope["path"].removeprefix(start))

        return check

    for slug, section in sections.items():
        for page in section.pages.values():
            if page.routes:
                prefix = f"/{slug}/{page.slug}"
                check = Depends(gate(slug, page, f"{private.prefix}{prefix}"))
                private.include_router(page.routes(pool, signed_in), prefix=prefix, dependencies=[check])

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
