"""The addresses that Populus calls. Timekeeping's and payroll's are there too, so that their screens work inside it.

Admins see and change everyone. Anyone else only sees their own record, once an admin has connected their login to it,
and can hand in their own tax forms.
"""

import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, ValidationError

from orinwon.accounts import User
from orinwon.pages import InputError
from sections.accounting.ledger import books, files
from sections.accounting.ledger.routes import download, names_for, tidy
from sections.payroll.engine import calendars, numbers, people
from sections.payroll.engine.people import Rate
from sections.payroll.engine.routes import make_routes as payroll_routes
from sections.payroll.engine.routes import read_limit, read_positive

from . import documents, lists, records, views

Name = Annotated[str, Field(max_length=200)]
Text = Annotated[str, Field(max_length=1000)]
Typed = Annotated[str, Field(max_length=40)]
State = Annotated[str, Field(max_length=2)]
Format = Literal["xlsx", "csv"]


class PersonalForm(BaseModel):
    name: Name
    preferred_name: Name = ""
    email: Name = ""
    personal_email: Name = ""
    phone: Typed = ""
    birth_date: date | None = None
    street: Name = ""
    city: Name = ""
    home_state: State = ""
    zip: Annotated[str, Field(max_length=10)] = ""
    i9_done: date | None = None
    authorized_until: date | None = None
    user_id: int | None = None
    # Empty keeps the one on file.
    ssn: Annotated[str, Field(max_length=20)] = ""


class JobForm(BaseModel):
    job_title: Name
    manager_id: int | None = None
    location_id: int | None = None
    # Only counts without a location.
    state: State = ""
    labor_id: int
    schedule: Literal[tuple(records.SCHEDULES)] = "full"
    weekly_hours: Typed = "40"
    worker_type: Literal[tuple(records.WORKERS)] = "regular"
    grade_id: int | None = None
    flsa_exempt: bool = False
    union_id: int | None = None
    sca_id: int | None = None
    sca_occupation: Name = ""
    sca_wage: Typed = ""
    hired: date


class PayForm(BaseModel):
    kind: Literal["hourly", "salary"]
    rate: Typed


class HireForm(BaseModel):
    personal: PersonalForm
    job: JobForm
    pay: PayForm
    # The pay period code. Without one, the first.
    calendar: int | None = None


class JobChangeForm(JobForm):
    starts: date
    reason: Name = ""


class PayChangeForm(PayForm):
    starts: date
    reason: Name = ""
    # How the difference for time that was paid already is paid.
    retro: Literal["next", "separate"] = "next"


class EndForm(BaseModel):
    day: date
    kind: Literal[tuple(records.ENDS)]
    reason: Text = ""
    may_return: bool = True


class ContactForm(BaseModel):
    kind: Literal[tuple(records.RELATIONS)]
    name: Name
    relationship: Name = ""
    phone: Typed = ""
    birth_date: date | None = None


class CredentialForm(BaseModel):
    kind: Literal[tuple(records.CREDENTIALS)]
    name: Name
    issuer: Name = ""
    earned: date | None = None
    expires: date | None = None


class DocumentForm(BaseModel):
    """What comes with a file. It is a header, so that nothing about anyone is in an address."""

    kind: Name
    name: Annotated[str, Field(max_length=300)]
    signed: date | None = None
    shared: bool = True


class ReasonForm(BaseModel):
    reason: Name = ""


class LocationForm(BaseModel):
    name: Name
    address: Text = ""
    state: State = ""
    active: bool = True


class GradeForm(BaseModel):
    code: Name
    name: Name = ""
    least: Typed
    most: Typed
    active: bool = True


class AgreementForm(BaseModel):
    kind: Literal["union", "sca"]
    name: Name
    number: Name = ""
    ends: date | None = None
    welfare: Typed = ""
    active: bool = True


async def uploaded(request: Request) -> bytes:
    content = bytearray()
    async for part in request.stream():
        content += part
        if len(content) > documents.LARGEST:
            raise InputError(f"That file is larger than {documents.LARGEST // 1_000_000} MB.")
    return bytes(content)


def about_file(x_document: Annotated[str, Header(max_length=4000)]) -> DocumentForm:
    try:
        return DocumentForm.model_validate(json.loads(unquote(x_document)))
    except (ValueError, ValidationError):
        raise InputError("Choose the file and what kind of document it is again.") from None


def read_job(form: JobForm) -> dict:
    return form.model_dump(exclude={"starts", "reason"}) | {
        "weekly_hours": read_positive(form.weekly_hours, "Hours per week"),
        "sca_wage": read_limit(form.sca_wage, "SCA minimum wage"),
    }


def read_rate(form: PayForm, starts: date) -> Rate:
    return Rate(starts, form.kind, read_positive(form.rate, "Pay"))


def send_file(name: str, media: str, content: bytes) -> Response:
    """The file as it was uploaded. It is never shown inside the website, where a harmful one could act as a page."""
    plain = "".join(letter if letter.isascii() and (letter.isalnum() or letter in " ._-") else "_" for letter in name)
    return Response(content, media_type=media, headers={
        "Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    })  # fmt: skip


def make_routes(pool: ConnectionPool, signed_in: Callable) -> APIRouter:
    routes = APIRouter()
    SignedIn = Annotated[User, Depends(signed_in)]

    def reading():
        with pool.connection() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield db

    def writing():
        with pool.connection() as db:
            books.lock(db)
            yield db

    Reading = Annotated[Connection, Depends(reading, scope="function")]
    Writing = Annotated[Connection, Depends(writing, scope="function")]
    Content = Annotated[bytes, Depends(uploaded)]
    About = Annotated[DocumentForm, Depends(about_file)]

    def logins(user: User, request: Request) -> dict[int, str]:
        return names_for(user, request)

    def private(value: object, response: Response) -> object:
        response.headers["Cache-Control"] = "no-store"
        return tidy(value)

    # My own record

    def my_id(db: Connection, user: User) -> int:
        row = db.execute("SELECT id FROM pay_employees WHERE user_id = %s", (user.id,)).fetchone()
        if not row:
            raise InputError("Your login isn't connected to an employee yet. An admin can do that.")
        return row["id"]

    @routes.get("/choices")
    def get_choices() -> dict:
        return views.choices()

    @routes.get("/mine")
    def my_record(db: Reading, user: SignedIn, request: Request, response: Response) -> dict:
        return private(views.person(db, my_id(db, user), date.today(), names_for(user, request), own=True), response)

    @routes.post("/mine/documents")
    def hand_in(about: About, content: Content, db: Writing, user: SignedIn, request: Request) -> dict:
        if not documents.KINDS.get(about.kind, ("", False))[1]:
            raise InputError("You can hand in tax forms here. Give anything else to an admin.")
        vault = request.app.state.vault
        id = documents.add(db, vault, user.id, my_id(db, user), about.kind, about.name, content, about.signed, True, date.today())
        return {"id": id}

    @routes.get("/mine/documents/{document}/file")
    def my_file(document: int, db: Writing, user: SignedIn, request: Request) -> Response:
        vault = request.app.state.vault
        return send_file(*documents.open_file(db, vault, user.id, my_id(db, user), document, date.today(), only_shared=True))

    # Everyone

    @routes.get("/overview")
    def get_overview(db: Reading, response: Response) -> dict:
        return private(views.overview(db, date.today()), response)

    @routes.get("/people")
    def list_people(db: Reading, response: Response) -> list[dict]:
        return private(views.directory(db, date.today()), response)

    @routes.get("/people/file")
    def people_file(db: Reading, format: Format = "xlsx") -> Response:
        today = date.today()
        header, rows = views.table(db, today)
        title, period = "People", f"{today:%B %-d, %Y}"
        if format == "csv":
            content = files.write_csv(header, rows)
        else:
            content = files.write_excel(books.load_settings(db)["company"], title, period, header, rows)
        response = download(content, f"{title} {period}", format)
        response.headers["Cache-Control"] = "no-store"
        return response

    @routes.get("/people/{id}")
    def get_person(id: int, db: Reading, user: SignedIn, request: Request, response: Response) -> dict:
        found = views.person(db, id, date.today(), names_for(user, request))
        if not found:
            raise HTTPException(404, "That person isn't here any more.")
        return private(found | {"logins": free_logins(db, id, user, request)}, response)

    def free_logins(db: Connection, id: int, user: User, request: Request) -> list[dict]:
        """The logins that this person could have: theirs, and those that nobody has."""
        taken = {row["user_id"] for row in db.execute("SELECT user_id FROM pay_employees WHERE user_id IS NOT NULL AND id <> %s", (id,))}
        return [{"id": login, "name": name} for login, name in logins(user, request).items() if login not in taken]

    @routes.post("/people")
    def hire(form: HireForm, db: Writing, user: SignedIn, request: Request) -> dict:
        personal = form.personal.model_dump(exclude={"ssn"})
        rate = read_rate(form.pay, form.job.hired)
        id = records.hire(db, user.id, personal, read_job(form.job), rate, date.today(), logins(user, request))
        numbers.save(db, request.app.state.vault, id, form.personal.ssn)
        if form.calendar:
            calendars.assign(db, user.id, form.calendar, [id], None, date.today())
        return {"id": id}

    @routes.post("/people/{id}/personal", status_code=204)
    def change_personal(id: int, form: PersonalForm, db: Writing, user: SignedIn, request: Request) -> None:
        numbers.save(db, request.app.state.vault, id, form.ssn)
        details = form.model_dump(exclude={"ssn"})
        records.change_personal(db, user.id, id, details, bool(form.ssn.strip()), date.today(), logins(user, request))

    @routes.post("/people/{id}/job", status_code=204)
    def change_job(id: int, form: JobChangeForm, db: Writing, user: SignedIn, request: Request) -> None:
        records.change_job(db, user.id, id, read_job(form), form.starts, form.reason, logins(user, request))

    @routes.post("/people/{id}/pay", status_code=204)
    def change_pay(id: int, form: PayChangeForm, db: Writing, user: SignedIn) -> None:
        records.change_pay(db, user.id, id, read_rate(form, form.starts), form.reason, form.retro)

    @routes.post("/people/{id}/pay/preview")
    def preview_pay(id: int, form: PayChangeForm, db: Writing) -> dict:
        return tidy(records.preview_retro(db, id, read_rate(form, form.starts)))

    @routes.post("/people/{id}/end", status_code=204)
    def end(id: int, form: EndForm, db: Writing, user: SignedIn) -> None:
        records.end(db, user.id, id, form.day, form.kind, form.reason, form.may_return)

    @routes.post("/people/{id}/end/take-back", status_code=204)
    def take_back_end(id: int, db: Writing, user: SignedIn) -> None:
        records.take_back_end(db, user.id, id, date.today())

    @routes.post("/people/{id}/delete", status_code=204)
    def delete_person(id: int, db: Writing) -> None:
        people.delete_employee(db, id)

    @routes.post("/people/{id}/contacts", status_code=204)
    def add_contact(id: int, form: ContactForm, db: Writing, user: SignedIn) -> None:
        records.add_contact(db, user.id, id, form.model_dump(), date.today())

    @routes.post("/people/{id}/contacts/{contact}/delete", status_code=204)
    def delete_contact(id: int, contact: int, db: Writing, user: SignedIn) -> None:
        records.remove(db, user.id, id, "hr_contacts", contact, date.today())

    @routes.post("/people/{id}/credentials", status_code=204)
    def add_credential(id: int, form: CredentialForm, db: Writing, user: SignedIn) -> None:
        records.add_credential(db, user.id, id, form.model_dump(), date.today())

    @routes.post("/people/{id}/credentials/{credential}/delete", status_code=204)
    def delete_credential(id: int, credential: int, db: Writing, user: SignedIn) -> None:
        records.remove(db, user.id, id, "hr_credentials", credential, date.today())

    # Tax forms and other files

    @routes.post("/people/{id}/documents")
    def add_document(id: int, about: About, content: Content, db: Writing, user: SignedIn, request: Request) -> dict:
        vault = request.app.state.vault
        return {"id": documents.add(db, vault, user.id, id, about.kind, about.name, content, about.signed, about.shared, date.today())}

    @routes.get("/people/{id}/documents/{document}/file")
    def get_document(id: int, document: int, db: Writing, user: SignedIn, request: Request) -> Response:
        return send_file(*documents.open_file(db, request.app.state.vault, user.id, id, document, date.today()))

    @routes.post("/people/{id}/documents/{document}/delete", status_code=204)
    def delete_document(id: int, document: int, form: ReasonForm, db: Writing, user: SignedIn) -> None:
        documents.delete(db, user.id, id, document, form.reason, date.today())

    # Locations, pay grades, and union and SCA agreements

    def pay_range(form: GradeForm) -> dict:
        amounts: dict[str, Decimal] = {"least": read_positive(form.least, "Lowest pay"), "most": read_positive(form.most, "Highest pay")}
        return form.model_dump() | amounts

    def agreement(form: AgreementForm) -> dict:
        return form.model_dump() | {"welfare": read_limit(form.welfare, "Health and welfare")}

    @routes.get("/setup")
    def get_setup(db: Reading) -> dict:
        return tidy({which: list(lists.load(db, which).values()) for which in lists.LISTS})

    @routes.post("/setup/locations")
    def add_location(form: LocationForm, db: Writing) -> dict:
        return {"id": lists.save(db, "locations", None, form.model_dump())}

    @routes.post("/setup/locations/{id}")
    def change_location(id: int, form: LocationForm, db: Writing) -> dict:
        return {"id": lists.save(db, "locations", id, form.model_dump())}

    @routes.post("/setup/grades")
    def add_grade(form: GradeForm, db: Writing) -> dict:
        return {"id": lists.save(db, "grades", None, pay_range(form))}

    @routes.post("/setup/grades/{id}")
    def change_grade(id: int, form: GradeForm, db: Writing) -> dict:
        return {"id": lists.save(db, "grades", id, pay_range(form))}

    @routes.post("/setup/agreements")
    def add_agreement(form: AgreementForm, db: Writing) -> dict:
        return {"id": lists.save(db, "agreements", None, agreement(form))}

    @routes.post("/setup/agreements/{id}")
    def change_agreement(id: int, form: AgreementForm, db: Writing) -> dict:
        return {"id": lists.save(db, "agreements", id, agreement(form))}

    @routes.post("/setup/{which}/{id}/delete", status_code=204)
    def delete_from_setup(which: Literal[tuple(lists.LISTS)], id: int, db: Writing) -> None:
        lists.delete(db, which, id)

    routes.include_router(payroll_routes(pool, signed_in))
    return routes
