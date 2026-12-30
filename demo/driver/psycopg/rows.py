"""The two shapes of rows that OrinWon asks for. A cursor compares with these, so they only have to exist."""


def dict_row() -> None:
    """Rows as dictionaries, which is what a cursor gives unless it is asked for something else."""


def tuple_row() -> None:
    """Rows as plain tuples, in the order of the columns."""
