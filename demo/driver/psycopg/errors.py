"""Database errors, by their SQL code."""


class Error(Exception):
    sqlstate = ""

    def __init__(self, message: str = "", fields: dict | None = None) -> None:
        super().__init__(message)
        self.fields = fields or {}


class ProgrammingError(Error):
    pass


class IntegrityError(Error):
    pass


class UniqueViolation(IntegrityError):
    sqlstate = "23505"


class ForeignKeyViolation(IntegrityError):
    sqlstate = "23503"


class NotNullViolation(IntegrityError):
    sqlstate = "23502"


class CheckViolation(IntegrityError):
    sqlstate = "23514"


class RaiseException(Error):
    """What a trigger refuses with RAISE EXCEPTION."""

    sqlstate = "P0001"


_KNOWN = {
    kind.sqlstate: kind
    for kind in (UniqueViolation, ForeignKeyViolation, NotNullViolation, CheckViolation, RaiseException)
}


def lookup(code: str) -> type[Error]:
    return _KNOWN.get(code) or (IntegrityError if code.startswith("23") else Error)
