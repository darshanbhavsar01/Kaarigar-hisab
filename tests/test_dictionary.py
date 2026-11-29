"""Wispr Flow dictionary export: format rules from the Wispr Flow bulk-import docs."""

import csv
import io

from fastapi.testclient import TestClient

from app.services import dictionary as d


def test_words_put_her_names_first_and_dedupe() -> None:
    words = d.words(["Rameshbhai", "Sethji"], ["Aari embroidery", "aari  EMBROIDERY", "Agarbatti"])
    assert words[:4] == ["Rameshbhai", "Sethji", "Aari embroidery", "Agarbatti"]
    assert "agarbatti" not in words  # same word as Agarbatti, case-insensitive
    assert all(len(w) <= d.MAX_LENGTH for w in words)


def test_entry_caps() -> None:
    many = [f"Seth{i}" for i in range(1500)] + ["x" * 61]
    words = d.words(many, [])
    assert len(words) == d.MAX_ENTRIES and "x" * 61 not in words


def test_corrections_split_honorifics() -> None:
    pairs = d.corrections(["Rameshbhai", "Sethji", "Kanta ben", "Mahesh"])
    assert ("Ramesh bhai", "Rameshbhai") in pairs
    assert ("Seth ji", "Sethji") in pairs
    assert all(right not in ("Kanta ben", "Mahesh") for _, right in pairs)
    assert ("agar batti", "agarbatti") in pairs
    assert len(d.corrections(["Rameshbhai", "Rameshbhai"])) == len(d.corrections(["Rameshbhai"]))


def test_csv_has_no_header_and_quotes_commas() -> None:
    text = d.to_csv([("Whisper Flow", "Wispr Flow"), ("a, b", "c")])
    assert text == 'Whisper Flow,Wispr Flow\r\n"a, b",c\r\n'
    assert d.to_csv(["Rameshbhai"]) == "Rameshbhai\r\n"


def test_download_routes(demo_client: TestClient) -> None:
    words = demo_client.get("/settings/dictionary.csv")
    assert words.headers["content-type"].startswith("text/csv")
    assert 'filename="kaarigar-words.csv"' in words.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(words.text)))
    assert rows[0] == ["Rameshbhai"] and all(len(r) == 1 for r in rows)
    fixes_text = demo_client.get("/settings/dictionary-corrections.csv").text
    fixes = list(csv.reader(io.StringIO(fixes_text)))
    assert ["Ramesh bhai", "Rameshbhai"] in fixes and all(len(r) == 2 for r in fixes)
    assert "Wispr Flow shabdkosh" in demo_client.get("/settings").text
