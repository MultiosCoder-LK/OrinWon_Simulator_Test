"""The shared tax data file: every published figure, by place and year, for Update Tax Data.

One file on the web serves every copy of OrinWon. It is made from the built-in figures and from
../taxes/published.json, which has what was published since. To make it, run

    .venv/bin/python -m sections.payroll.engine.taxfile tax-data.json

The button only downloads the file. It sends nothing about the company, and nothing counts for
payroll before someone accepts it. See docs/payroll.md.
"""

import json
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from psycopg import Connection
from psycopg.types.json import Jsonb

from orinwon.pages import InputError

from . import places
from .places import built_in

FORMAT = 1
LOCAL = ":local"
SITE = re.compile(r"https://([\w-]+\.)+[a-z]{2,}(:\d+)?(/\S*)?", re.I)
REDUCTIONS = ["IRS Form 940, Schedule A", "https://www.irs.gov/forms-pubs/about-form-940"]
MOST_BYTES = 10_000_000
NEWER = "The tax data file is made for a newer version of OrinWon."
UNREADABLE = "The tax data file couldn't be read. Try again later."


# What there is


def topics_of(place: str) -> list[tuple[str, str]]:
    """The taxes of one group: the place and the topic of each."""
    if place.endswith(LOCAL):
        state = place.removesuffix(LOCAL)
        return [(code, "local") for code, about in sorted(built_in("local").items()) if about["state"] == state]
    if place == "us":
        return [("us", topic) for topic in ("law", "federal", "reductions")]
    found = [] if built_in("law")[place].get("none") else [(place, "law")]
    if place in built_in("withholding"):
        found.append((place, "withholding"))
    return [*found, (place, "unemployment"), *((place, f"program:{code}") for code in built_in("programs").get(place, {}))]


def name_of(place: str) -> str:
    if place == "us":
        return "Federal"
    name = built_in("law")[place.removesuffix(LOCAL)]["name"]
    return f"{name}, local taxes" if place.endswith(LOCAL) else name


def groups() -> list[str]:
    """The federal government, every state, and the local taxes of each."""
    local = {about["state"] for about in built_in("local").values()}
    states = sorted((state for state in built_in("law") if state != "us"), key=name_of)
    return ["us", *(group for state in states for group in ([state, state + LOCAL] if state in local else [state]))]


def spots() -> list[tuple[str, str, str]]:
    """Every tax that payroll has: its group, the place and the topic."""
    return [(group, at, topic) for group in groups() for at, topic in topics_of(group)]


def _title(place: str, topic: str) -> str:
    if topic == "local":
        return f"{built_in('local')[place]['name']} tax"
    if topic.startswith("program:"):
        return built_in("programs")[place][topic.partition(":")[2]]["name"]
    return {
        "law": "Yearly income tax", "withholding": "What to withhold from pay", "unemployment": "State unemployment",
        "federal": "What employers withhold and pay", "reductions": "More federal unemployment tax with Form 940",
    }[topic]  # fmt: skip


def _plain(value):
    """Without notes and sources, and with numbers that JSON can hold, so that two can be compared."""
    if isinstance(value, dict):
        return {name: _plain(each) for name, each in value.items() if name not in places.HIDDEN}
    if isinstance(value, list):
        return [_plain(each) for each in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    number = float(value)
    return int(number) if number.is_integer() else number


# Making the file


def _links(place: str, topic: str, own: dict) -> list[list[str]]:
    if own.get("sources") or own.get("source"):
        return own.get("sources") or [own["source"]]
    if topic == "local":
        return built_in("local")[place].get("sources", [])
    if topic.startswith("program:"):
        return built_in("programs")[place][topic.partition(":")[2]].get("sources", [])
    if topic == "reductions":
        return [REDUCTIONS]
    return places.FEDERAL_SOURCES


def _figures(topic: str, own: dict) -> dict:
    if topic == "reductions":
        return {state: _plain(float(percent)) for state, percent in own.items()}
    return _plain(own)


def make() -> dict:
    found = {}
    for _, place, topic in spots():
        for year, own in places._source(place, topic).items():
            if places.is_known(topic, own):
                source, url = _links(place, topic, own)[0]
                found[place, topic, int(year)] = {"figures": _figures(topic, own), "source": source, "url": url}
    news = json.loads((places.FOLDER / "published.json").read_text())
    for one in news["taxes"]:
        found[one["place"], one["topic"], one["year"]] = {name: one[name] for name in ("figures", "source", "url", "checked") if name in one}
    for (place, topic, year), one in found.items():
        places.check_figures(place, topic, year, one["figures"])
    taxes = [{"place": place, "topic": topic, "year": year} | one for (place, topic, year), one in sorted(found.items())]
    return {"format": FORMAT, "published": news["published"], "taxes": taxes}


def write(path: Path) -> int:
    """One line for each tax and year, so that a change is easy to see."""
    made = make()
    lines = ",\n".join(json.dumps(one, separators=(",", ":")) for one in made["taxes"])
    path.write_text(f'{{"format": {FORMAT}, "published": "{made["published"]}", "taxes": [\n{lines}\n]}}\n')
    return len(made["taxes"])


# Reading it


def download(address: str) -> str:
    parts = urlsplit(address)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")):
        raise InputError("TAX_DATA_URL in .env has to start with https://.")
    # Some servers and caches would keep giving an old one.
    request = urllib.request.Request(address, headers={"User-Agent": "OrinWon", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            content = answer.read(MOST_BYTES + 1)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise InputError(f"There is no tax data file at {address} yet.") from None
        raise InputError(f"{parts.hostname} couldn't give the tax data file. Try again later.") from None
    except OSError:
        raise InputError(f"{parts.hostname} can't be reached. Check the internet connection, then try again.") from None
    if len(content) > MOST_BYTES:
        raise InputError(UNREADABLE)
    return content.decode("utf-8", errors="replace")


def read(text: str) -> tuple[date, list[dict]]:
    try:
        found = json.loads(text)
        if found["format"] != FORMAT:
            raise InputError(NEWER)
        taxes = found["taxes"]
        if not isinstance(taxes, list) or not all(isinstance(one, dict) for one in taxes):
            raise InputError(UNREADABLE)
        return date.fromisoformat(found["published"]), taxes
    except InputError:
        raise
    except (ValueError, KeyError, TypeError):
        raise InputError(UNREADABLE) from None


def _amounts(value, path: str = "") -> dict[str, float]:
    if isinstance(value, dict):
        return {name: each for key, one in value.items() for name, each in _amounts(one, f"{path}.{key}").items()}
    if isinstance(value, list):
        return {name: each for index, one in enumerate(value) for name, each in _amounts(one, f"{path}.{index}").items()}
    return {path: float(value)} if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else {}


def _warnings(before: dict, after: dict, url: str) -> list[str]:
    found = []
    old, new = _amounts(before), _amounts(after)
    if any(old[name] and abs(new[name] / old[name] - 1) > 0.5 for name in old.keys() & new.keys()):
        found.append("An amount moved by more than half, so check it against the source.")
    host = url.split("/")[2].lower()
    if not re.search(r"\.(gov|us|mil)(:\d+)?$", host):
        found.append(f"{host} may not be a government site.")
    return found


def _new(figures: places.Figures, place: str, topic: str, year: int, given: dict) -> tuple[dict, dict | None, int | None] | None:
    """The figures of the file, with those of now and their year. None if they are the same."""
    years = figures.years(place, topic)
    newest = max((one for one in years if one <= year), default=None)
    before = _figures(topic, years[newest]) if newest is not None else None
    after = _figures(topic, given)
    if topic == "unemployment":
        # A rate that someone entered already stays while the file doesn't have it.
        kept = before if before and newest == year else {}
        after = {name: kept.get(name) if after.get(name) is None else after[name] for name in after | kept}
    if newest == year and _known(after) == _known(before or {}):
        return None
    return after, before, newest


def _known(figures: dict) -> dict:
    return {name: each for name, each in figures.items() if each is not None}


def compare(db: Connection, user_id: int, text: str) -> int:
    """Keep what is new or different in the file, for someone to decide on. Returns the id of the update."""
    published, taxes = read(text)
    id = db.execute(
        "INSERT INTO pay_tax_updates (published, user_id) VALUES (%s, %s) RETURNING id", (published, user_id)
    ).fetchone()["id"]
    figures = places.Figures(db, published)
    group_of = {(place, topic): group for group, place, topic in spots()}
    counts: dict[str, dict] = {group: {"confirmed": 0, "left_out": []} for group in group_of.values()}
    unknown = 0
    for one in taxes:
        group = group_of.get((one.get("place"), one.get("topic")))
        if group is None:
            unknown += 1
            continue
        place, topic, year = one["place"], one["topic"], one.get("year")
        title = _title(place, topic)
        try:
            url, source = str(one["url"]).strip(), " ".join(str(one["source"]).split())[:200]
            if not isinstance(year, int) or not places.FIRST_YEAR <= year <= 2100 or not SITE.fullmatch(url) or not source:
                raise InputError("It has no year or no link to a source.")
            found = _new(figures, place, topic, year, one["figures"])
            if found is None:
                counts[group]["confirmed"] += 1
                continue
            after = _figures(topic, places.check_figures(place, topic, year, found[0]))
        except (InputError, ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
            reason = error if isinstance(error, InputError) else "The figures could not be read."
            counts[group]["left_out"].append(f"{title}, {year}: {reason}")
            continue
        _, before, newest = found
        db.execute(
            """
            INSERT INTO pay_tax_findings (update_id, place, topic, year, figures, before, before_year, source, url, note)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (update_id, place, topic, year) DO NOTHING
            """,
            (id, place, topic, year, Jsonb(after), Jsonb(before), newest, source, url[:290], " ".join(_warnings(before or {}, after, url))),
        )
    if unknown:
        counts["us"]["left_out"].append(f"The file has {unknown} more figures, for taxes that this version of OrinWon doesn't have.")
    for position, (group, count) in enumerate(counts.items()):
        db.execute(
            "INSERT INTO pay_tax_results (update_id, place, position, message, confirmed) VALUES (%s, %s, %s, %s, %s)",
            (id, group, position, "\n".join(count["left_out"]), count["confirmed"]),
        )
    return id


# What the screen shows, and deciding


def latest(db: Connection) -> dict | None:
    """The newest update, with what it found."""
    row = db.execute("SELECT id, published, user_id, started_at FROM pay_tax_updates ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return None
    results = db.execute(
        "SELECT place, message, confirmed FROM pay_tax_results WHERE update_id = %s ORDER BY position", (row["id"],)
    ).fetchall()
    findings = db.execute("SELECT * FROM pay_tax_findings WHERE update_id = %s ORDER BY year DESC, id", (row["id"],)).fetchall()
    for one in results:
        one["name"] = name_of(one["place"])
        taxes = topics_of(one["place"])
        one["findings"] = [
            {name: each[name] for name in ("id", "topic", "year", "figures", "before", "before_year", "source", "url", "note", "decision")}
            | {"title": _title(each["place"], each["topic"])}
            for each in findings
            if (each["place"], each["topic"]) in taxes
        ]
    return row | {"places": results}


def decide(db: Connection, user_id: int, ids: list[int], accept: bool) -> None:
    for id in sorted(set(ids)):
        row = db.execute(
            "SELECT * FROM pay_tax_findings WHERE id = %s FOR UPDATE", (id,)
        ).fetchone()
        if not row or row["decision"]:
            raise InputError("Someone has decided on that already. Reload the page.")
        if accept:
            source = f"{row['source']}, {row['url']}"
            places.save_figures(db, user_id, row["place"], row["topic"], row["year"], row["figures"], source)
        db.execute("UPDATE pay_tax_findings SET decision = %s WHERE id = %s", ("accepted" if accept else "declined", id))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Say where to write the file, such as tax-data.json.")
    print(f"{write(Path(sys.argv[1]))} figures written to {sys.argv[1]}.")
