"""The student's name on what the app serves (notice.py). No Frappe needed.

    python3 -m pytest tests/test_notice.py -q
"""
from __future__ import annotations

import datetime as dt
import io
import stat
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from solrtraining_material import notice  # noqa: E402

DAY = dt.date(2027, 2, 17)
DECK = ("<!doctype html>\n<!--\n  © 2026 Cominvent AS · solrtraining.com. All rights reserved.\n"
        "  Do not copy.\n-->\n<html lang=\"en\"><head><title>Faceting</title></head>"
        "<body><!-- not ours --></body></html>").encode("utf-8")


def a_zip(names=("lab-faceting/labctl", "lab-faceting/LICENSE.txt", "lab-faceting/data/x.json")) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            info = zipfile.ZipInfo(n)
            info.external_attr = (0o755 if n.endswith("labctl") else 0o644) << 16
            z.writestr(info, "content of " + n)
    return out.getvalue()


def test_a_reference_is_short_stable_and_not_the_address():
    ref = notice.reference("Kari@Example.com")
    assert ref == notice.reference(" kari@example.com ")
    assert len(ref) == 9 and ref[4] == "-" and "kari" not in ref.lower()
    assert ref != notice.reference("ola@example.com")


def test_the_line_has_name_date_and_reference_and_no_address():
    line = notice.line("Kari Nordmann", "3F9A-2B7C", DAY, "D1 · Schema, Analysis & Indexing")
    assert line == "Licensed to Kari Nordmann · D1 · Schema, Analysis & Indexing · 2027-02-17 · ref 3F9A-2B7C"
    assert "@" not in line


def test_a_name_cannot_break_out_of_a_comment_or_an_attribute():
    assert notice.clean('Kari --> <script>x</script>\n"N"') == 'Kari -  script x /script  "N"'.replace("  ", " ")
    page = notice.mark_html(DECK, 'A --> "B" <i>', "AAAA-BBBB", DAY).decode("utf-8")
    comment = page[page.index("<!--"):page.index("-->")]
    assert "Licensed to A - \"B\" i" in comment          # still inside the first comment
    assert 'content="A - &quot;B&quot; i"' in page


def test_a_page_gets_the_name_in_its_comment_and_a_meta():
    page = notice.mark_html(DECK, "Kari Nordmann", "3F9A-2B7C", DAY).decode("utf-8")
    assert page.startswith("<!doctype html>\n<!--\n  Licensed to Kari Nordmann · 2027-02-17 · ref 3F9A-2B7C\n"
                           "  © 2026 Cominvent AS")
    assert '<meta name="st-licensed-to" content="Kari Nordmann"></head>' in page
    assert page.count("Licensed to") == 1 and page.endswith("<body><!-- not ours --></body></html>")


def test_a_page_without_the_comment_gets_one():
    page = notice.mark_html(b"<!doctype html>\n<html><head></head><body></body></html>",
                            "Kari Nordmann", "3F9A-2B7C", DAY).decode("utf-8")
    assert page.startswith("<!doctype html>\n<!-- Licensed to Kari Nordmann · 2027-02-17 · ref 3F9A-2B7C -->\n<html>")
    assert 'name="st-licensed-to"' in page


def test_a_zip_gets_the_file_in_its_top_folder_and_keeps_everything_else():
    before = a_zip()
    after = notice.mark_zip(before, notice.zip_text("Kari Nordmann", "3F9A-2B7C", DAY, "tromso"))
    with zipfile.ZipFile(io.BytesIO(after)) as z:
        assert z.testzip() is None
        assert z.namelist()[-1] == "lab-faceting/LICENSED-TO.txt"
        text = z.read("lab-faceting/LICENSED-TO.txt").decode("utf-8")
        assert text.splitlines()[0] == "Licensed to Kari Nordmann · tromso · 2027-02-17 · ref 3F9A-2B7C"
        assert "@" not in text
        assert stat.S_IMODE(z.getinfo("lab-faceting/labctl").external_attr >> 16) == 0o755
        assert z.read("lab-faceting/data/x.json") == b"content of lab-faceting/data/x.json"
    assert len(after) - len(before) < 600


def test_a_zip_with_no_single_top_folder_gets_the_file_at_its_root():
    after = notice.mark_zip(a_zip(("a/x", "b/y")), "t")
    assert zipfile.ZipFile(io.BytesIO(after)).namelist()[-1] == "LICENSED-TO.txt"
    after = notice.mark_zip(a_zip(("a/x", "README")), "t")
    assert zipfile.ZipFile(io.BytesIO(after)).namelist()[-1] == "LICENSED-TO.txt"


def test_only_pages_and_zips_are_marked():
    assert notice.marks("index.html") == "html" and notice.marks("lab-x.ZIP") == "zip"
    assert notice.marks("thumb.jpg") is None and notice.marks("deck-abc.js") is None
    assert notice.mark("thumb.jpg", b"\xff\xd8", "K", "R", DAY) == b"\xff\xd8"
