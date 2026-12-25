"""Serve solrtraining.com course material from /material/… behind LMS access control.

Registered through the `page_renderer` hook, so Frappe asks this class first for
every website path. It answers only for /material/… and lets everything else fall
through to the normal LMS pages.

Access rules, in order:
  1. Not logged in            → redirect to /login (with a redirect-to back here)
  2. Staff role               → allowed (System Manager / Course Creator / Moderator)
  3. Enrolled in the course   → allowed  (LMS Enrollment)
  4. In a batch that includes the course → allowed  (LMS Batch Enrollment + Batch Course)
  5. A delivery's lab zip     → only for students of that delivery's batch
  6. otherwise                → 403

Material (slide decks, lab instructions, lab bundles) is plain static content
living OUTSIDE the web root, under
    sites/<site>/private/material/solr<N>/<chapter-slug>/…
so the only way to reach it is through this renderer. The Solr major version is a
folder around the chapters (solrtraining.com, decision 204): each version folder has
its own material.json and its own shared assets/, so the material of two Solr versions
is served side by side and one is never read for the other. The unversioned form of
before, private/material/<chapter-slug>/…, is still served. Content is deployed
separately (rsync from the solrtraining.com repo) — never baked into the image.
"""
from __future__ import annotations

import json
import mimetypes
import os
import posixpath
import re
from pathlib import Path

import frappe
from werkzeug.wrappers import Response

from solrtraining_material import notice

MATERIAL_SUBPATH = ("private", "material")
MANIFEST = "material.json"          # {"<chapter-slug>": {"courses": ["<lms course>", …]}}
VERSION_DIR = re.compile(r"solr\d+")  # /material/solr10/<chapter-slug>/…
STAFF_ROLES = {"System Manager", "Course Creator", "Moderator", "LMS Admin"}
INDEX = "index.html"

# Directories under the material root that are NOT a chapter and carry no course
# content: the shared build bundle (reveal.js, the deck theme) that every deck
# references as /material/solr<N>/assets/…. They are served to any signed-in user —
# gating them per chapter would 403 the stylesheet and script of a deck the
# student is entitled to, leaving them a page of unstyled HTML.
# Keep chapter imagery in the deck's own img/ directory so it stays gated.
SHARED_DIRS = {"assets"}


def material_root() -> Path:
    return Path(frappe.get_site_path(*MATERIAL_SUBPATH))


def split_version(rel: str) -> tuple[str, str]:
    """("solr10", "faceting/lab") for "solr10/faceting/lab", and ("", rel) for a path
    with no version folder in front."""
    first, _, rest = rel.partition("/")
    return (first, rest) if VERSION_DIR.fullmatch(first) else ("", rel)


def load_manifest(version: str = "") -> dict:
    """chapter-slug → {courses: [...]}. Deployed alongside the decks, so the app
    never hardcodes curriculum. Missing manifest entry ⇒ staff-only (fail closed).
    Each Solr version folder has its own; `version` is "solr10", or "" for the
    unversioned material of before."""
    path = material_root() / version / MANIFEST
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except Exception:
        frappe.log_error(frappe.get_traceback(), "solrtraining_material: bad material.json")
        return {}


def courses_for(chapter: str, version: str = "") -> list[str]:
    """Every course that contains this chapter.

    A chapter sold standalone is also generated into the module course that
    contains it, so ownership is a list. `course` (singular) is still read for
    manifests written before that change.
    """
    entry = load_manifest(version).get(chapter) or {}
    courses = entry.get("courses") or ([entry["course"]] if entry.get("course") else [])
    return [c for c in courses if c]


def in_delivery(delivery: str) -> bool:
    """A student of the batch this delivery became.

    A batch has its own lab zip, with only the labs sold in it, so its manifest entry is
    {"delivery": "<slug>"} and courses do not open it. The batch is found through the
    Delivery Reminders document the sync writes for it; without one, nobody is let in."""
    batches = frappe.get_all("Delivery Reminders", filters={"delivery": delivery},
                             pluck="batch")
    return bool(batches and frappe.db.exists(
        "LMS Batch Enrollment", {"member": frappe.session.user, "batch": ["in", batches]}))


def training_of(chapter: str, version: str = "") -> str:
    """What a lab zip was downloaded as part of, for LICENSED-TO.txt: the delivery, or
    the title of the first course that owns the chapter."""
    entry = load_manifest(version).get(chapter) or {}
    if entry.get("delivery"):
        return str(entry["delivery"])
    courses = courses_for(chapter, version)
    return (frappe.db.get_value("LMS Course", courses[0], "title") or courses[0]) if courses else ""


def is_staff() -> bool:
    return bool(STAFF_ROLES & set(frappe.get_roles()))


def has_course_access(course: str) -> bool:
    """Enrolled directly, or a member of a batch that includes this course."""
    user = frappe.session.user
    if frappe.db.exists("LMS Enrollment", {"member": user, "course": course}):
        return True
    # Classroom cohorts: any batch the user is enrolled in that lists this course.
    batches = frappe.get_all("LMS Batch Enrollment", filters={"member": user},
                             pluck="batch")
    if batches and frappe.db.exists("Batch Course", {"parent": ["in", batches],
                                                     "course": course}):
        return True
    return False


def safe_material_file(rel_path: str) -> Path | None:
    """Resolve a request path inside the decks root, refusing traversal.

    Frappe 301-redirects any `*.html` request to the extension-less path before a
    page renderer is consulted, so /material/<chapter>/lab.html arrives here as
    `<chapter>/lab`. An extension-less miss therefore retries with `.html` — the
    retry stays inside the root because it only appends a suffix to an
    already-validated path.
    """
    root = material_root().resolve()
    target = (root / rel_path).resolve()
    if root not in target.parents and target != root:
        return None
    if target.is_dir():
        target = target / INDEX
    if not target.is_file() and not target.suffix:
        html = target.with_suffix(".html")
        if html.is_file():
            return html
    return target if target.is_file() else None


class MaterialRenderer:
    """Frappe page renderer for /material/solr<N>/<chapter>/<file>."""

    def __init__(self, path: str, http_status_code: int | None = None):
        self.path = (path or "").strip("/")
        self.http_status_code = http_status_code or 200

    # ── routing ───────────────────────────────────────────────────────────
    def can_render(self) -> bool:
        return self.path == "material" or self.path.startswith("material/")

    # ── serving ───────────────────────────────────────────────────────────
    def render(self) -> Response:
        rel = self.path[len("material"):].lstrip("/")
        if not rel:
            return self._forbidden("No material requested.")

        # Access is decided on the path the file will be read from, so `..` is worked
        # out first: <chapter>/../<other chapter>/… must be judged as the other
        # chapter, not as the one the student may open. A path that climbs out of the
        # material is nobody's.
        rel = posixpath.normpath(rel)
        if rel == ".." or rel.startswith("../"):
            return Response("Not found.", status=404, mimetype="text/plain")
        # The chapter is the first folder inside the version folder, and it is looked
        # up in that version's manifest and in no other.
        version, inner = split_version(rel)
        if not inner:
            return self._forbidden("No material requested.")
        chapter = inner.split("/")[0]

        if frappe.session.user == "Guest":
            target = frappe.utils.get_url(f"/material/{rel}")
            return Response(status=302, headers={
                "Location": f"/login?redirect-to={frappe.utils.quote(target)}"})

        if not is_staff() and chapter not in SHARED_DIRS:
            delivery = (load_manifest(version).get(chapter) or {}).get("delivery")
            courses = courses_for(chapter, version)
            if delivery:
                if not in_delivery(delivery):
                    return self._forbidden(
                        "This download is for the students of one training. "
                        "If you are attending it, ask your instructor to add you.")
            elif not courses:
                return self._forbidden(
                    "This material is not published to students yet.")
            elif not any(has_course_access(c) for c in courses):
                return self._forbidden(
                    "You do not have access to this course's material. "
                    "If you are attending a class, ask your instructor to add you.")

        f = safe_material_file(rel)
        if not f:
            return Response("Not found.", status=404, mimetype="text/plain")

        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        headers = {
            # Course material is proprietary: never let a shared cache keep a copy.
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        }
        # A deck, a lab page or a lab zip is marked with the name of whoever it is sent
        # to (notice.py). That can only be done to bytes this app sends itself, so these
        # files never go to nginx, whatever X-Accel says. The shared bundle is not marked.
        if chapter not in SHARED_DIRS and notice.marks(f.name):
            return Response(self._marked(f, chapter, version), status=200, mimetype=ctype,
                            headers=headers)
        # nginx does the file I/O when X-Accel is configured for the site;
        # otherwise we stream it ourselves (fine for deck-sized assets).
        accel = os.environ.get("SOLRTRAINING_MATERIAL_XACCEL")
        if accel:
            rel_to_root = f.relative_to(material_root().resolve())
            headers["X-Accel-Redirect"] = f"{accel.rstrip('/')}/{rel_to_root}"
            return Response(b"", status=200, mimetype=ctype, headers=headers)
        return Response(f.read_bytes(), status=200, mimetype=ctype, headers=headers)

    # ── helpers ───────────────────────────────────────────────────────────
    def _marked(self, f: Path, chapter: str, version: str = "") -> bytes:
        """The file with the student's name in it. Marking never costs the page: if it
        fails, the file goes out as it is and the error is logged."""
        data = f.read_bytes()
        try:
            name, ref = notice.licensee()
            return notice.mark(f.name, data, name, ref, frappe.utils.getdate(),
                               training=training_of(chapter, version))
        except Exception:
            frappe.log_error(frappe.get_traceback(), "solrtraining_material: could not mark a download")
            return data

    def _forbidden(self, message: str) -> Response:
        html = (f"<!doctype html><meta charset=utf-8>"
                f"<title>Course material — access</title>"
                f"<div style=\"font:17px/1.6 system-ui;max-width:38rem;margin:15vh auto;"
                f"padding:0 1.5rem;color:#14202c\">"
                f"<h1 style=\"color:#082b50;font-size:1.5rem\">Material not available</h1>"
                f"<p>{frappe.utils.escape_html(message)}</p>"
                f"<p><a href=\"/courses\" style=\"color:#1597d4\">← Back to your courses</a></p>"
                f"</div>")
        return Response(html, status=403, mimetype="text/html")
