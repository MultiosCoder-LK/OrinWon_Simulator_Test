"""Update Tax Data from the shared file."""

import json
from datetime import date

import pytest

from orinwon.pages import InputError
from sections.payroll.engine import places, taxfile
from sections.payroll.engine.federal import YEARS

from .test_payroll import payroll  # noqa: F401


def test_a_new_federal_year_can_be_paid(payroll):  # noqa: F811
    """A year that isn't built in counts once both its figures and its brackets are there."""
    with payroll.pool.connection() as db:
        id = db.execute("SELECT id FROM users LIMIT 1").fetchone()["id"]
        with pytest.raises(Exception, match="Update Tax Data"):
            places.find_year(db, 2028)
        figures, law = places.federal.FIGURES[2027], places.built_in("law")["us"]["years"]["2027"]
        places.save_figures(db, id, "us", "federal", 2028, figures | {"social_security_cap": 200_000}, "Test")
        with pytest.raises(Exception, match="Update Tax Data"):
            places.find_year(db, 2028)
        places.save_figures(db, id, "us", "law", 2028, law, "Test")
        year = places.find_year(db, 2028)
        assert year.social_security_cap == 200_000 and year.standard == YEARS[2027].standard
        assert 2028 in places.load_years(db)
        with pytest.raises(Exception, match="other rates"):
            rates = {filing: [[start, 11 if rate == 10 else rate] for start, rate in rows] for filing, rows in law["rates"].items()}
            places.save_figures(db, id, "us", "law", 2028, law | {"rates": rates}, "Test")
        db.execute("TRUNCATE pay_tax_figures")


def test_built_in_years_are_the_same_in_the_form_of_the_page():
    assert all(places.federal.FIGURES[year]["social_security_cap"] == own.social_security_cap for year, own in YEARS.items())
    assert YEARS[2026].social_security == places.Decimal("0.062") and YEARS[2026].unemployment == places.Decimal("0.006")


# The shared tax data file


@pytest.fixture
def shared(payroll, monkeypatch):  # noqa: F811
    """The file as it is made from this version, which a test can change before the button is pressed."""
    made = taxfile.make()
    monkeypatch.setattr(taxfile, "download", lambda address: made if isinstance(made, str) else json.dumps(made))
    yield made
    with payroll.pool.connection() as db:
        db.execute("TRUNCATE pay_tax_updates, pay_tax_figures CASCADE")


def press(payroll):  # noqa: F811
    payroll.post("tax-updates")
    found = payroll.get("tax-updates")["latest"]
    return found, [one | {"group": each["place"]} for each in found["places"] for one in each["findings"]]


def entry(shared, place, topic, year):
    return next(one for one in shared["taxes"] if (one["place"], one["topic"], one["year"]) == (place, topic, year))


def test_the_file_only_has_what_was_published_since(payroll, shared):  # noqa: F811
    found, findings = press(payroll)
    news = json.loads((places.FOLDER / "published.json").read_text())["taxes"]
    assert sorted((one["group"], one["topic"], one["year"]) for one in findings) == sorted((one["place"], one["topic"], one["year"]) for one in news)
    assert not any(one["message"] for one in found["places"])
    assert sum(one["confirmed"] for one in found["places"]) == len(shared["taxes"]) - len(news)
    # Once they are accepted, nothing is new.
    payroll.post("tax-updates/findings", {"findings": [one["id"] for one in findings], "accept": True})
    assert press(payroll)[1] == []


def test_figures_of_several_years_are_compared_and_accepted(payroll, shared):  # noqa: F811
    entry(shared, "ga", "unemployment", 2025)["figures"]["base"] = 9600
    new = entry(shared, "us", "federal", 2027)
    shared["taxes"] += [new | {"year": 2028}, entry(shared, "us", "law", 2027) | {"year": 2028}]
    findings = [one for one in press(payroll)[1] if one["group"] in ("us", "ga")]
    assert {(one["group"], one["topic"], one["year"], one["before_year"]) for one in findings} == {
        ("ga", "unemployment", 2025, 2025), ("us", "federal", 2028, 2027), ("us", "law", 2028, 2027),
    }  # fmt: skip
    with payroll.pool.connection() as db, pytest.raises(Exception, match="Update Tax Data"):
        places.find_year(db, 2028)
    payroll.post("tax-updates/findings", {"findings": [one["id"] for one in findings], "accept": True})
    with payroll.pool.connection() as db:
        assert places.find_year(db, 2028).social_security_cap == YEARS[2027].social_security_cap
        assert places.Figures(db, date(2025, 6, 1)).find("ga", "unemployment")[0]["base"] == 9600


def test_what_someone_entered_stays_while_the_file_lacks_it(payroll, shared):  # noqa: F811
    payroll.post("tax-figures/ga/unemployment/2027", {"figures": {"base": 9500, "min": 0.1, "max": 8.1, "new": 2.7}, "source": "Notice"})
    assert not [one for one in press(payroll)[1] if one["group"] == "ga"]
    entry(shared, "ga", "unemployment", 2027)["figures"]["base"] = 9700
    found = next(one for one in press(payroll)[1] if one["group"] == "ga")
    assert found["figures"] == {"base": 9700, "min": 0.1, "max": 8.1, "new": 2.7}


def test_a_file_with_mistakes_does_no_harm(payroll, shared):  # noqa: F811
    entry(shared, "ga", "unemployment", 2026)["figures"]["base"] = -5
    entry(shared, "ca", "unemployment", 2026).update(figures={"base": 1}, url="javascript:alert(1)")
    shared["taxes"].append({"place": "zz", "topic": "law", "year": 2027, "figures": {}, "source": "x", "url": "https://x.gov"})
    found, findings = press(payroll)
    said = {one["place"]: one["message"] for one in found["places"]}
    assert "negative" in said["ga"] and "link to a source" in said["ca"] and "1 more figures" in said["us"]
    assert not any(one["group"] in ("ga", "ca") for one in findings)


@pytest.mark.parametrize("text", ["<html>", "[]", '{"format": 1}', '{"format": 1, "published": "soon", "taxes": []}', '{"format": 1, "published": "2027-01-01", "taxes": [1]}'])
def test_something_else_than_the_file_is_refused(payroll, monkeypatch, text):  # noqa: F811
    monkeypatch.setattr(taxfile, "download", lambda address: text)
    assert "couldn't be read" in payroll.refused("tax-updates", {})
    monkeypatch.setattr(taxfile, "download", lambda address: '{"format": 2, "published": "2027-01-01", "taxes": []}')
    assert "newer version" in payroll.refused("tax-updates", {})


def test_the_file_is_written_and_only_safe_addresses_are_opened(tmp_path):
    assert taxfile.write(tmp_path / "tax-data.json") > 2000
    assert json.loads((tmp_path / "tax-data.json").read_text()) == taxfile.make()
    for address in ("http://example.com/x", "file:///etc/passwd", ""):
        with pytest.raises(InputError, match="https"):
            taxfile.download(address)


def test_doubtful_figures_say_so(payroll, shared):  # noqa: F811
    one = entry(shared, "ga", "unemployment", 2026)
    one["figures"]["base"] *= 3
    one["url"] = "https://blog.example.com/x"
    note = next(found for found in press(payroll)[1] if found["group"] == "ga")["note"]
    assert "more than half" in note and "blog.example.com" in note


def test_a_decision_is_made_once(payroll, shared):  # noqa: F811
    entry(shared, "ga", "unemployment", 2026)["figures"]["base"] += 500
    found = next(one for one in press(payroll)[1] if one["group"] == "ga")
    payroll.post("tax-updates/findings", {"findings": [found["id"]], "accept": True})
    assert "already" in payroll.refused("tax-updates/findings", {"findings": [found["id"]], "accept": False})
    topic = next(one for one in payroll.get("tax-figures/ga/2026")["topics"] if one["topic"] == "unemployment")
    assert found["url"] in topic["changed"]["source"]
