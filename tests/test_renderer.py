"""Tests for the material renderer's routing and access rules.

Runs without a Frappe installation: a stub `frappe` module is injected before
import, so the access logic can be verified on a laptop (and in CI) rather than
only on a live site.

    python3 -m pytest tests/ -q      (or: python3 tests/test_renderer.py)
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

# ── stub frappe ───────────────────────────────────────────────────────────
frappe = types.ModuleType("frappe")
frappe.session = types.SimpleNamespace(user="Guest")
frappe._site_path = ""
frappe._roles: list[str] = []
frappe._enrollments: list[dict] = []
frappe._batch_enrollments: list[str] = []
frappe._batch_courses: list[dict] = []
frappe._deliveries: dict[str, str] = {}           # delivery slug → batch


def get_site_path(*parts):
    return str(Path(frappe._site_path).joinpath(*parts))


def get_roles():
    return frappe._roles


class _DB:
    def exists(self, doctype, filters):
        if doctype == "LMS Enrollment":
            return any(e["member"] == filters["member"] and e["course"] == filters["course"]
                       for e in frappe._enrollments)
        if doctype == "Batch Course":
            batches = filters["parent"][1]
            return any(bc["parent"] in batches and bc["course"] == filters["course"]
                       for bc in frappe._batch_courses)
        if doctype == "LMS Batch Enrollment":
            return any(b in filters["batch"][1] for b in frappe._batch_enrollments)
        return False


def get_all(doctype, filters=None, pluck=None):
    if doctype == "LMS Batch Enrollment":
        return list(frappe._batch_enrollments)
    if doctype == "Delivery Reminders":
        return [b for d, b in frappe._deliveries.items() if d == filters["delivery"]]
    return []


frappe._names: dict[str, str] = {}                  # user → full name


def get_value(doctype, name, field):
    if doctype == "User":
        return frappe._names.get(name)
    return {"course-a": "Course A"}.get(name) if doctype == "LMS Course" else None


_DB.get_value = staticmethod(get_value)
frappe.get_site_path = get_site_path
frappe.get_roles = get_roles
frappe.db = _DB()
frappe.get_all = get_all
frappe.log_error = lambda *a, **k: None
frappe.get_traceback = lambda: ""
frappe.utils = types.SimpleNamespace(
    get_url=lambda p: "https://lms.example.com" + p,
    quote=lambda s: s.replace(":", "%3A").replace("/", "%2F"),
    escape_html=lambda s: s,
    getdate=lambda: __import__("datetime").date(2027, 2, 17),
)
sys.modules["frappe"] = frappe

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from solrtraining_material import renderer  # noqa: E402


# ── fixtures ──────────────────────────────────────────────────────────────
def setup_site(tmp: Path, manifest: dict | None = None) -> None:
    chapter = tmp / "private" / "material" / "cloud-architecture"
    chapter.mkdir(parents=True, exist_ok=True)
    (chapter / "index.html").write_text("<h1>deck</h1>")
    (chapter / "app.js").write_text("console.log(1)")
    (chapter / "lab.html").write_text("<h1>lab</h1>")
    (tmp / "private" / "secret.txt").write_text("not course material")
    if manifest is not None:
        (tmp / "private" / "material" / "material.json").write_text(json.dumps(manifest))
    frappe._site_path = str(tmp)
    frappe._roles = []
    frappe._enrollments = []
    frappe._batch_enrollments = []
    frappe._batch_courses = []


def render(path: str):
    return renderer.MaterialRenderer(path).render()


# ── tests ─────────────────────────────────────────────────────────────────
def test_can_render_only_material_paths():
    r = renderer.MaterialRenderer
    assert r("material/cloud-architecture/index.html").can_render()
    assert r("material").can_render()
    assert not r("courses/solr-cloud-architecture").can_render()
    assert not r("").can_render()
    assert not r("materialise/x").can_render()


def test_guest_is_redirected_to_login(tmp_path):
    setup_site(tmp_path, {"cloud-architecture": {"course": "solr-cloud-architecture"}})
    frappe.session.user = "Guest"
    res = render("material/cloud-architecture/index.html")
    assert res.status_code == 302
    assert "/login?redirect-to=" in res.headers["Location"]


def test_enrolled_student_gets_the_material(tmp_path):
    setup_site(tmp_path, {"cloud-architecture": {"course": "solr-cloud-architecture"}})
    frappe.session.user = "student@example.com"
    frappe._enrollments = [{"member": "student@example.com", "course": "solr-cloud-architecture"}]
    res = render("material/cloud-architecture/index.html")
    assert res.status_code == 200
    assert b"deck" in res.get_data()
    assert res.headers["Cache-Control"].startswith("private")


def test_other_course_student_is_refused(tmp_path):
    setup_site(tmp_path, {"cloud-architecture": {"course": "solr-cloud-architecture"}})
    frappe.session.user = "student@example.com"
    frappe._enrollments = [{"member": "student@example.com", "course": "solr-dense-vectors"}]
    res = render("material/cloud-architecture/index.html")
    assert res.status_code == 403


def test_classroom_batch_member_gets_access(tmp_path):
    """Jan's requirement: adding a course to a running batch grants the whole class."""
    setup_site(tmp_path, {"cloud-architecture": {"course": "solr-cloud-architecture"}})
    frappe.session.user = "student@example.com"
    frappe._batch_enrollments = ["autumn-2026-ops"]
    frappe._batch_courses = [{"parent": "autumn-2026-ops", "course": "solr-cloud-architecture"}]
    res = render("material/cloud-architecture/index.html")
    assert res.status_code == 200


def test_chapter_shared_by_two_courses(tmp_path):
    """A chapter sold standalone is also generated into the module course that
    contains it — enrollment in either one grants the material."""
    setup_site(tmp_path, {"cloud-architecture":
                          {"courses": ["solr-cloud-architecture", "solr-operations-1"]}})
    frappe.session.user = "student@example.com"
    frappe._enrollments = [{"member": "student@example.com", "course": "solr-operations-1"}]
    assert render("material/cloud-architecture/index.html").status_code == 200
    frappe._enrollments = [{"member": "student@example.com", "course": "solr-cloud-architecture"}]
    assert render("material/cloud-architecture/index.html").status_code == 200
    frappe._enrollments = [{"member": "student@example.com", "course": "solr-dense-vectors"}]
    assert render("material/cloud-architecture/index.html").status_code == 403


def test_legacy_singular_course_key_still_works(tmp_path):
    """Manifests written before chapter reuse used {"course": "..."}."""
    setup_site(tmp_path, {"cloud-architecture": {"course": "solr-cloud-architecture"}})
    frappe.session.user = "s@example.com"
    frappe._enrollments = [{"member": "s@example.com", "course": "solr-cloud-architecture"}]
    assert render("material/cloud-architecture/index.html").status_code == 200


def test_staff_bypasses_enrollment(tmp_path):
    setup_site(tmp_path, {})           # empty manifest on purpose
    frappe.session.user = "jh@cominvent.com"
    frappe._roles = ["System Manager"]
    assert render("material/cloud-architecture/index.html").status_code == 200


def test_unmapped_chapter_is_staff_only(tmp_path):
    """Fail closed: a chapter missing from material.json is never served to students."""
    setup_site(tmp_path, {})
    frappe.session.user = "student@example.com"
    frappe._enrollments = [{"member": "student@example.com", "course": "solr-cloud-architecture"}]
    assert render("material/cloud-architecture/index.html").status_code == 403


def test_directory_serves_index(tmp_path):
    setup_site(tmp_path, {"cloud-architecture": {"course": "c"}})
    frappe.session.user = "s@example.com"
    frappe._enrollments = [{"member": "s@example.com", "course": "c"}]
    assert render("material/cloud-architecture/").status_code == 200


def test_asset_content_type(tmp_path):
    setup_site(tmp_path, {"cloud-architecture": {"course": "c"}})
    frappe.session.user = "s@example.com"
    frappe._enrollments = [{"member": "s@example.com", "course": "c"}]
    res = render("material/cloud-architecture/app.js")
    assert res.status_code == 200
    assert "javascript" in res.mimetype


def test_path_traversal_is_refused(tmp_path):
    setup_site(tmp_path, {"cloud-architecture": {"course": "c"}})
    frappe.session.user = "s@example.com"
    frappe._enrollments = [{"member": "s@example.com", "course": "c"}]
    frappe._roles = ["System Manager"]          # even staff cannot escape the root
    res = render("material/cloud-architecture/../../secret.txt")
    assert res.status_code == 404


def test_one_chapter_does_not_open_another_by_climbing(tmp_path):
    """Access is judged on the path the file is read from. Before 0.7.0 it was judged on
    the first folder as written, so <my chapter>/../<another chapter>/… served the other
    chapter to a student of mine."""
    setup_site(tmp_path, {"cloud-architecture": {"courses": ["c"]}, "faceting": {"courses": ["f"]}})
    other = tmp_path / "private" / "material" / "faceting"
    other.mkdir()
    (other / "index.html").write_text("<h1>faceting deck</h1>")
    frappe.session.user = "s@example.com"
    frappe._enrollments = [{"member": "s@example.com", "course": "c"}]
    assert render("material/cloud-architecture/index.html").status_code == 200
    res = render("material/cloud-architecture/../faceting/index.html")
    assert res.status_code == 403 and b"faceting deck" not in res.get_data()
    assert render("material/assets/../faceting/index.html").status_code == 403
    # ./ and a doubled slash are still the chapter they name
    assert render("material/./cloud-architecture//index.html").status_code == 200


def test_lab_assets_share_the_same_gate(tmp_path):
    """Lab instructions live behind the same access rules as the slides."""
    setup_site(tmp_path, {"cloud-architecture": {"course": "c"}})
    frappe.session.user = "s@example.com"
    frappe._enrollments = [{"member": "s@example.com", "course": "c"}]
    assert render("material/cloud-architecture/lab.html").status_code == 200
    frappe._enrollments = []
    assert render("material/cloud-architecture/lab.html").status_code == 403


def test_extensionless_path_falls_back_to_html(tmp_path):
    """Frappe 301s /…/lab.html to /…/lab before any renderer runs, so the
    extension-less form must still find lab.html."""
    setup_site(tmp_path, {"cloud-architecture": {"courses": ["c"]}})
    frappe.session.user = "s@example.com"
    frappe._enrollments = [{"member": "s@example.com", "course": "c"}]
    res = render("material/cloud-architecture/lab")
    assert res.status_code == 200
    assert b"lab" in res.get_data()


def test_html_fallback_cannot_escape_the_root(tmp_path):
    setup_site(tmp_path, {"cloud-architecture": {"courses": ["c"]}})
    (tmp_path / "private" / "secret.html").write_text("nope")
    frappe.session.user = "s@example.com"
    frappe._roles = ["System Manager"]
    assert render("material/cloud-architecture/../../secret").status_code == 404


def test_shared_bundle_is_served_to_any_signed_in_user(tmp_path):
    """Decks reference /material/assets/deck.js. Gating that per chapter would
    serve an entitled student unstyled HTML with no reveal.js."""
    setup_site(tmp_path, {"cloud-architecture": {"courses": ["c"]}})
    shared = tmp_path / "private" / "material" / "assets"
    shared.mkdir(parents=True, exist_ok=True)
    (shared / "deck.js").write_text("reveal()")
    frappe.session.user = "s@example.com"
    frappe._enrollments = []                       # enrolled in nothing at all
    res = render("material/assets/deck.js")
    assert res.status_code == 200
    assert b"reveal()" in res.get_data()


def test_shared_bundle_still_requires_login(tmp_path):
    setup_site(tmp_path, {})
    shared = tmp_path / "private" / "material" / "assets"
    shared.mkdir(parents=True, exist_ok=True)
    (shared / "deck.js").write_text("reveal()")
    frappe.session.user = "Guest"
    assert render("material/assets/deck.js").status_code == 302


def test_missing_file_is_404(tmp_path):
    setup_site(tmp_path, {"cloud-architecture": {"course": "c"}})
    frappe.session.user = "s@example.com"
    frappe._roles = ["System Manager"]
    assert render("material/cloud-architecture/nope.html").status_code == 404


def test_the_windows_page_is_shared_by_every_course(tmp_path):
    """solrtraining.com's material build gives the Windows setup page a manifest entry
    owned by every course (solrtraining.com#207). To the renderer it is a chapter: a
    student of any one course, or of a batch with one, gets it, and nobody else."""
    setup_site(tmp_path, {"WINDOWS": {"course": "course-a", "courses": ["course-a", "course-b"]}})
    (tmp_path / "private" / "material" / "WINDOWS.html").write_text("<h1>WSL2</h1>")
    windows = "material/WINDOWS"

    frappe.session.user = "outsider@example.com"
    assert render(windows).status_code == 403

    frappe.session.user = "student@example.com"       # enrolled in one course only
    frappe._enrollments = [{"member": "student@example.com", "course": "course-b"}]
    # Frappe has already taken .html off the path; the file is found all the same
    assert render(windows).status_code == 200 and b"WSL2" in render(windows).data

    frappe._enrollments = []                          # in a batch with one course
    frappe._batch_enrollments = ["tromso"]
    frappe._batch_courses = [{"parent": "tromso", "course": "course-a"}]
    assert render(windows).status_code == 200


def test_a_lab_zip_is_for_the_students_of_its_own_batch(tmp_path):
    """A batch has its own lab zip, with the labs sold in it (solrtraining.com, decision
    195). Being in a course, or in another batch with the same course, is not enough."""
    setup_site(tmp_path, {"labs-tromso": {"delivery": "tromso"},
                          "cloud-architecture": {"courses": ["course-a"]}})
    folder = tmp_path / "private" / "material" / "labs-tromso"
    folder.mkdir()
    (folder / "solrtraining-labs.zip").write_bytes(b"PK\x03\x04")
    bundle = "material/labs-tromso/solrtraining-labs.zip"
    frappe._deliveries = {"tromso": "batch-t", "oslo": "batch-o"}

    frappe.session.user = "student@example.com"
    frappe._enrollments = [{"member": "student@example.com", "course": "course-a"}]
    frappe._batch_enrollments = ["batch-o"]
    frappe._batch_courses = [{"parent": "batch-o", "course": "course-a"}]
    assert render("material/cloud-architecture").status_code == 200
    assert render(bundle).status_code == 403

    frappe._batch_enrollments = ["batch-o", "batch-t"]
    res = render(bundle)
    assert res.status_code == 200 and res.data.startswith(b"PK")
    assert res.mimetype == "application/zip"

    frappe._deliveries = {}                           # not synced yet: closed
    assert render(bundle).status_code == 403
    frappe._roles = ["Moderator"]                     # staff get everything
    assert render(bundle).status_code == 200

    frappe._roles = []
    frappe.session.user = "Guest"
    assert render(bundle).status_code == 302


def test_a_served_page_and_zip_carry_the_students_name(tmp_path):
    """solrtraining.com issue 342: the copy says whose it is, the shared bundle and the
    pictures do not, and with X-Accel on the app still sends what it has to mark."""
    import io, os, zipfile
    from solrtraining_material import notice
    setup_site(tmp_path, {"cloud-architecture": {"courses": ["course-a"]}})
    root = tmp_path / "private" / "material"
    (root / "cloud-architecture" / "index.html").write_text(
        "<!doctype html>\n<!--\n  © Cominvent AS\n-->\n<html><head></head><body>deck</body></html>")
    (root / "cloud-architecture" / "thumb.jpg").write_bytes(b"\xff\xd8jpeg")
    with zipfile.ZipFile(root / "cloud-architecture" / "lab-cloud-architecture.zip", "w") as z:
        z.writestr("lab-cloud-architecture/labctl", "#!/bin/sh")
    (root / "assets").mkdir()
    (root / "assets" / "index.html").write_text("<!doctype html>\n<html><head></head></html>")
    frappe.session.user = "student@example.com"
    frappe._names = {"student@example.com": "Kari Nordmann"}
    frappe._enrollments = [{"member": "student@example.com", "course": "course-a"}]
    ref = notice.reference("student@example.com")

    for accel in (None, "/protected-material"):
        if accel:
            os.environ["SOLRTRAINING_MATERIAL_XACCEL"] = accel
        page = render("material/cloud-architecture").get_data(as_text=True)
        assert page.startswith(f"<!doctype html>\n<!--\n  Licensed to Kari Nordmann · 2027-02-17 · ref {ref}\n")
        assert '<meta name="st-licensed-to" content="Kari Nordmann">' in page
        assert "student@example.com" not in page
        res = render("material/cloud-architecture/lab-cloud-architecture.zip")
        assert "X-Accel-Redirect" not in res.headers
        with zipfile.ZipFile(io.BytesIO(res.data)) as z:
            text = z.read("lab-cloud-architecture/LICENSED-TO.txt").decode()
        assert text.startswith(f"Licensed to Kari Nordmann · Course A · 2027-02-17 · ref {ref}\n")
        assert "@" not in text

    # not marked: a picture goes to nginx, and the shared bundle names nobody
    try:
        assert render("material/cloud-architecture/thumb.jpg").headers["X-Accel-Redirect"].endswith("thumb.jpg")
    finally:
        del os.environ["SOLRTRAINING_MATERIAL_XACCEL"]
    assert b"Licensed" not in render("material/assets/index.html").data

    # an account without a name is named by its reference, and a failure costs nothing
    frappe._names = {}
    assert f"Licensed to account {ref}" in render("material/cloud-architecture").get_data(as_text=True)
    real, notice.licensee = notice.licensee, lambda: 1 / 0
    try:
        assert render("material/cloud-architecture").get_data(as_text=True).startswith("<!doctype html>\n<!--\n  ©")
    finally:
        notice.licensee = real


if __name__ == "__main__":
    import tempfile, traceback
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            with tempfile.TemporaryDirectory() as d:
                fn(Path(d)) if fn.__code__.co_argcount else fn()
            print(f"  ✓ {name}")
        except Exception:
            failed += 1
            print(f"  ✗ {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)


# ── the Solr version folder (solrtraining.com, decision 204) ────────────────
def versioned_site(tmp: Path) -> None:
    """Solr 10 and Solr 11 material side by side, each with its own manifest: the same
    chapter belongs to a different course in each."""
    setup_site(tmp, {})
    for version, course in (("solr10", "ca-v10"), ("solr11", "ca-v11")):
        root = tmp / "private" / "material" / version
        (root / "cloud-architecture").mkdir(parents=True)
        (root / "cloud-architecture" / "index.html").write_text(f"<h1>{version} deck</h1>")
        (root / "cloud-architecture" / "lab.html").write_text(f"<h1>{version} lab</h1>")
        (root / "assets").mkdir()
        (root / "assets" / "deck.js").write_text(f"reveal('{version}')")
        (root / "WINDOWS.html").write_text("<h1>WSL2</h1>")
        (root / "material.json").write_text(json.dumps({
            "cloud-architecture": {"course": course, "courses": [course]},
            "WINDOWS": {"course": course, "courses": [course]}}))


def test_a_version_folder_has_its_own_manifest(tmp_path):
    versioned_site(tmp_path)
    frappe.session.user = "student@example.com"
    frappe._enrollments = [{"member": "student@example.com", "course": "ca-v10"}]
    res = render("material/solr10/cloud-architecture")
    assert res.status_code == 200 and b"solr10 deck" in res.get_data()
    # Frappe has taken .html off the path
    assert b"solr10 lab" in render("material/solr10/cloud-architecture/lab").get_data()
    assert render("material/solr10/WINDOWS").status_code == 200
    # The Solr 10 course does not open the Solr 11 material, and the other way round
    assert render("material/solr11/cloud-architecture").status_code == 403
    assert render("material/solr11/WINDOWS").status_code == 403
    frappe._enrollments = [{"member": "student@example.com", "course": "ca-v11"}]
    assert render("material/solr10/cloud-architecture").status_code == 403
    assert b"solr11 deck" in render("material/solr11/cloud-architecture").get_data()


def test_a_version_folder_fails_closed(tmp_path):
    versioned_site(tmp_path)
    frappe.session.user = "student@example.com"
    frappe._enrollments = [{"member": "student@example.com", "course": "ca-v10"}]
    assert render("material/solr10").status_code == 403            # the folder itself
    assert render("material/solr10/").status_code == 403
    assert render("material/solr10/material.json").status_code == 403
    assert render("material/solr10/no-such-chapter/index.html").status_code == 403
    assert render("material/solr12/cloud-architecture").status_code == 403   # no manifest
    assert render("material/solr10/cloud-architecture/../../../secret.txt").status_code == 404
    # Entitled to Solr 10 only: climbing out of the chapter into Solr 11 is judged as
    # Solr 11 material
    assert render("material/solr10/cloud-architecture/../../solr11/cloud-architecture/index.html"
                  ).status_code == 403
    frappe.session.user = "Guest"
    res = render("material/solr10/cloud-architecture")
    assert res.status_code == 302 and "solr10" in res.headers["Location"]


def test_the_shared_bundle_of_a_version_is_for_any_signed_in_user(tmp_path):
    versioned_site(tmp_path)
    frappe.session.user = "nobody@example.com"
    frappe._enrollments = []
    res = render("material/solr10/assets/deck.js")
    assert res.status_code == 200 and b"reveal('solr10')" in res.get_data()
    frappe.session.user = "Guest"
    assert render("material/solr10/assets/deck.js").status_code == 302


def test_a_page_under_a_version_folder_is_marked_with_the_students_name(tmp_path):
    versioned_site(tmp_path)
    frappe.session.user = "student@example.com"
    frappe._names = {"student@example.com": "Kari Nordmann"}
    frappe._enrollments = [{"member": "student@example.com", "course": "ca-v10"}]
    (tmp_path / "private" / "material" / "solr10" / "cloud-architecture" / "lab.html").write_text(
        "<!doctype html>\n<!--\n  © Cominvent AS\n-->\n<html><head></head><body>lab</body></html>")
    page = render("material/solr10/cloud-architecture/lab").get_data(as_text=True)
    assert "Licensed to Kari Nordmann" in page
    assert '<meta name="st-licensed-to" content="Kari Nordmann">' in page
    frappe._names = {}
