"""Whose copy it is: the student's name on the material this app serves.

The decks, lab pages and lab zips are the same files for everybody (solrtraining.com
builds them, with a copyright notice from its content-db/material-notice.yaml). This
module marks the copy one person is being sent, while it is being sent:

  a deck or lab page   a first line in the © comment at its top, and
                       <meta name="st-licensed-to" content="…">, which the deck's own
                       script shows on its notice slide and in the footer of every
                       slide, so every page of a PDF made from it carries the name
  a lab zip            LICENSED-TO.txt in its top folder; ./labctl prints its first line

A name, a date and a short reference. Never the e-mail address: the name is personal
data enough, and the reference is what finds the account (`reference()`, `whose()`).

It deters; it proves nothing. The file can be deleted and the name edited.

Everything here but `licensee()` and `whose()` is free of Frappe, so it is tested
offline. The marks are an agreement with solrtraining.com (its content-db/notice.py and
slides/theme/plugins/chrome.js): the form of the comment, NAME_META and ZIP_FILE.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import io
import re
import zipfile

NAME_META = "st-licensed-to"
ZIP_FILE = "LICENSED-TO.txt"
# The © comment solrtraining.com writes straight after the doctype.
_COMMENT = re.compile(rb"\A(<!doctype html>\s*<!--[ \t]*\n)", re.I)
_HEAD_END = re.compile(rb"</head>", re.I)


def reference(user: str) -> str:
    """A short, stable reference for an account, such as 3F9A-2B7C. It names nobody to
    a reader, and `whose()` finds the account it was made from."""
    digest = hashlib.sha256(user.strip().lower().encode("utf-8")).hexdigest()[:8].upper()
    return f"{digest[:4]}-{digest[4:]}"


def clean(name: str) -> str:
    """A name as it may be written into a file: one line, no markup."""
    name = re.sub(r"[\x00-\x1f\x7f<>]", " ", name or "")
    name = re.sub(r"-{2,}", "-", name)            # "--" would end an HTML comment
    return re.sub(r"\s+", " ", name).strip()[:80]


def line(name: str, ref: str, day: dt.date, training: str = "") -> str:
    """The one line that says whose copy it is."""
    parts = [f"Licensed to {clean(name)}"]
    if clean(training):
        parts.append(clean(training))
    return " · ".join(parts + [day.isoformat(), f"ref {ref}"])


def mark_html(page: bytes, name: str, ref: str, day: dt.date) -> bytes:
    """A deck or a lab page, with the name in it. A page that is not built the way
    solrtraining.com builds them comes back with as much as could be added."""
    who = line(name, ref, day).encode("utf-8")
    page, n = _COMMENT.subn(lambda m: m.group(1) + b"  " + who + b"\n", page, count=1)
    if not n:
        page = re.sub(rb"\A(<!doctype html>\s*)", lambda m: m.group(1) + b"<!-- " + who + b" -->\n",
                      page, count=1, flags=re.I)
    meta = f'<meta name="{NAME_META}" content="{html.escape(clean(name), quote=True)}">'.encode("utf-8")
    return _HEAD_END.sub(lambda m: meta + m.group(0), page, count=1)


def zip_text(name: str, ref: str, day: dt.date, training: str = "") -> str:
    return (line(name, ref, day, training) + "\n\n"
            "This copy of the solrtraining.com course material was downloaded by the person\n"
            "named above and is licensed to that person alone. Please do not pass it on.\n"
            "LICENSE.txt, beside this file, has the terms.\n")


def mark_zip(archive: bytes, text: str) -> bytes:
    """The zip with LICENSED-TO.txt added to its top folder (or its root, when it has
    no single top folder). Nothing in it is rewritten: the new entry and a new
    directory are appended, so file modes stay and it costs milliseconds."""
    out = io.BytesIO(archive)
    with zipfile.ZipFile(out, "a", zipfile.ZIP_DEFLATED) as z:
        tops = {n.split("/", 1)[0] for n in z.namelist() if "/" in n}
        loose = any("/" not in n for n in z.namelist())
        where = f"{tops.pop()}/{ZIP_FILE}" if len(tops) == 1 and not loose else ZIP_FILE
        if where in z.namelist():
            return archive
        info = zipfile.ZipInfo(where, date_time=dt.datetime.now().timetuple()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        z.writestr(info, text)
    return out.getvalue()


def marks(filename: str) -> str | None:
    """"html" or "zip" for a file that is marked, None for every other file."""
    lower = filename.lower()
    return "html" if lower.endswith((".html", ".htm")) else "zip" if lower.endswith(".zip") else None


def mark(filename: str, data: bytes, name: str, ref: str, day: dt.date, training: str = "") -> bytes:
    kind = marks(filename)
    if kind == "html":
        return mark_html(data, name, ref, day)
    if kind == "zip":
        return mark_zip(data, zip_text(name, ref, day, training))
    return data


# ── Frappe ────────────────────────────────────────────────────────────────────────
def licensee() -> tuple[str, str]:
    """(name, reference) of the signed-in user. The account's full name; an account
    without one is named by its reference alone."""
    import frappe
    user = frappe.session.user
    ref = reference(user)
    name = clean(frappe.db.get_value("User", user, "full_name") or "")
    return name or f"account {ref}", ref


def whose(ref: str) -> list[str]:
    """The accounts a reference belongs to: for Jan, from `bench console`, when a
    marked copy has turned up. Reads every enabled and disabled user once."""
    import frappe
    wanted = ref.strip().upper()
    return [u for u in frappe.get_all("User", pluck="name") if reference(u) == wanted]
