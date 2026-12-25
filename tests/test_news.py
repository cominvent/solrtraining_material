"""Tests for the student's choice about news of new courses (cominvent/solrtraining.com#343).

Frappe is stubbed, so these run anywhere:

    python3 -m pytest tests/ -q      (or: python3 tests/test_news.py)
"""
from __future__ import annotations

import importlib
import re
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solrtraining_material import hooks  # noqa: E402

APP = ROOT / "solrtraining_material"
ANNA, BO = "anna@example.com", "bo@example.com"
SECRET = "the-site-secret"


class News(unittest.TestCase):
    def setUp(self):
        self.users = {ANNA: {"enabled": 1}}          # the User table
        self.session = "Guest"
        self.calls, self.errors, self.whitelisted = [], [], {}
        self.signup_creates = True
        self.broken_db = False
        self.lms_form = "lms/templates/signup-form.html"

        def get_value(doctype, name, field=None):
            if self.broken_db:
                raise RuntimeError("no database")
            if isinstance(name, dict):
                key = (name.get("email") or name.get("name") or "")
                row = self.users.get(key)
                if row is None or ("enabled" in name and not row.get("enabled")):
                    return None
                return key
            return (self.users.get(name) or {}).get(field)

        def set_value(doctype, name, values, update_modified=True):
            self.users[name].update(values)

        def whitelist(allow_guest=False, methods=None):
            def mark(fn):
                self.whitelisted[fn.__name__] = (allow_guest, methods)
                return fn
            return mark

        def call(method, **kwargs):
            self.calls.append((method, kwargs))
            if self.signup_creates:
                self.users.setdefault(kwargs["email"], {"enabled": 1})
            return (1, "If this email can be used, you will get an email with the next step.")

        def throw(message, exc=Exception):
            raise exc(message)

        def get_attr(path):
            if self.lms_form is None:
                raise ImportError(path)
            return lambda: self.lms_form

        def module(name, **attrs):
            m = types.ModuleType(name)
            vars(m).update(attrs)
            return m

        self.frappe = module(
            "frappe", whitelist=whitelist, call=call, throw=throw, get_attr=get_attr,
            PermissionError=PermissionError,
            db=SimpleNamespace(get_value=get_value, set_value=set_value),
            session=SimpleNamespace(user="Guest"),
            get_all=lambda doctype, filters, **k: sorted(
                u for u, row in self.users.items()
                if row.get("st_course_news") and row.get("enabled") and row.get("last_login")),
            log_error=lambda **k: self.errors.append(k["title"]))
        stubs = {
            "frappe": self.frappe,
            "frappe.utils": module("frappe.utils", get_url=lambda p: "https://lms" + p,
                                   now_datetime=lambda: "2026-12-26 10:00:00"),
            "frappe.utils.password": module("frappe.utils.password",
                                            get_encryption_key=lambda: SECRET),
        }
        patcher = mock.patch.dict(sys.modules, stubs)
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.modules.pop("solrtraining_material.news", None)
        self.news = importlib.import_module("solrtraining_material.news")
        self.addCleanup(sys.modules.pop, "solrtraining_material.news", None)

    def sign_in(self, user):
        self.frappe.session.user = user

    # ── the key in a link ──────────────────────────────────────────────────────────
    def test_a_key_is_for_one_address_and_one_site(self):
        key = self.news.key(ANNA, SECRET)
        self.assertRegex(key, r"^[0-9a-f]{32}$")
        self.assertEqual(key, self.news.key(" Anna@Example.com ", SECRET))
        self.assertNotEqual(key, self.news.key(BO, SECRET))
        self.assertNotEqual(key, self.news.key(ANNA, "another-site"))
        self.assertTrue(self.news.valid(ANNA, key, SECRET))
        for user, given in ((BO, key), (ANNA, ""), (ANNA, None), ("", key), (ANNA, key[:-1])):
            self.assertFalse(self.news.valid(user, given, SECRET), (user, given))

    def test_the_link_for_a_mail(self):
        link = self.news.course_news_link("a+b@example.com")
        self.assertEqual(link, "https://lms/course-news?user=a%2Bb%40example.com&key="
                         + self.news.key("a+b@example.com", SECRET))

    def test_a_mail_is_never_lost_to_the_link_or_the_answer(self):
        self.broken_db = True
        self.assertTrue(self.news.course_news_wanted(ANNA))     # so the mail asks nothing
        with mock.patch.object(self.news, "_secret", side_effect=RuntimeError):
            self.assertEqual(self.news.course_news_link(ANNA), "https://lms/course-news")
        self.assertEqual(len(self.errors), 2)

    # ── the page's button ──────────────────────────────────────────────────────────
    def test_nobody_is_asked_for_until_they_say_yes(self):
        self.assertFalse(self.news.course_news_wanted(ANNA))

    def test_a_signed_in_student_turns_it_on_and_off(self):
        self.sign_in(ANNA)
        self.assertEqual(self.news.choose(on="1"), {"on": True})
        self.assertEqual(self.users[ANNA], {
            "enabled": 1, "st_course_news": 1, "st_course_news_at": "2026-12-26 10:00:00",
            "st_course_news_from": "course-news page"})
        self.assertTrue(self.news.course_news_wanted(ANNA))
        self.assertEqual(self.news.choose(on=0), {"on": False})
        self.assertEqual(self.users[ANNA]["st_course_news"], 0)

    def test_a_link_from_a_mail_works_without_logging_in(self):
        key = self.news.key(ANNA, SECRET)
        self.assertEqual(self.news.choose(on=1, user=ANNA, key=key), {"on": True})
        self.assertEqual(self.users[ANNA]["st_course_news_from"], "link in a mail")

    def test_a_guest_without_a_valid_link_changes_nothing(self):
        self.users[BO] = {"enabled": 0}
        for user, key in ((None, None), (ANNA, "0" * 32), (ANNA, self.news.key(BO, SECRET)),
                          (BO, self.news.key(BO, SECRET)),            # a disabled account
                          ("nobody@example.com", self.news.key("nobody@example.com", SECRET))):
            with self.subTest(user=user), self.assertRaises(PermissionError):
                self.news.choose(on=1, user=user, key=key)
        self.assertNotIn("st_course_news", self.users[ANNA])

    def test_a_bad_link_does_not_fall_back_to_whoever_is_signed_in(self):
        self.sign_in(ANNA)
        with self.assertRaises(PermissionError):
            self.news.choose(on=1, user=BO, key="0" * 32)
        self.assertNotIn("st_course_news", self.users[ANNA])

    def test_the_button_takes_a_post_only(self):
        self.assertEqual(self.whitelisted["choose"], (True, ["POST"]))

    # ── the sign-up form ───────────────────────────────────────────────────────────
    def sign_up(self, **more):
        args = {"email": BO, "full_name": "Bo", "verify_terms": 1, "user_category": "", **more}
        return self.news.lms_sign_up(**args), args

    def test_a_ticked_box_is_saved_with_the_new_account(self):
        reply, args = self.sign_up(course_news="1")
        self.assertEqual(reply[0], 1)
        del args["course_news"]                     # the LMS never sees our argument
        self.assertEqual(self.calls, [("lms.lms.user.sign_up", args)])
        self.assertEqual((self.users[BO]["st_course_news"], self.users[BO]["st_course_news_from"]),
                         (1, "sign-up form"))

    def test_an_unticked_box_saves_nothing(self):
        self.sign_up()
        self.sign_up(email="c@example.com", course_news="0")
        self.assertNotIn("st_course_news", self.users[BO])
        self.assertNotIn("st_course_news", self.users["c@example.com"])

    def test_signing_up_again_does_not_answer_for_an_existing_account(self):
        reply, _ = self.sign_up(email=ANNA, course_news=1)
        self.assertEqual(reply[0], 1)               # the LMS's reply, the same as for anybody
        self.assertNotIn("st_course_news", self.users[ANNA])

    def test_a_sign_up_the_lms_refused_saves_nothing(self):
        self.signup_creates = False
        self.sign_up(course_news=1)
        self.assertNotIn(BO, self.users)
        self.assertEqual(self.errors, [])

    def test_the_box_never_costs_the_sign_up(self):
        self.broken_db = True
        reply, _ = self.sign_up(course_news=1)
        self.assertEqual(reply[0], 1)
        self.assertEqual(self.errors, ["course news: sign-up lookup failed"])

    def test_frappes_own_sign_up_is_covered_too(self):
        self.news.frappe_sign_up(email=BO, full_name="Bo", redirect_to="", course_news=1)
        self.assertEqual(self.calls[0][0], "frappe.core.doctype.user.user.sign_up")
        self.assertEqual(self.users[BO]["st_course_news"], 1)

    def test_the_form_follows_the_one_the_lms_would_show(self):
        self.assertEqual(self.news.signup_template(),
                         "solrtraining_material/templates/signup_lms.html")
        self.lms_form = "frappe/templates/signup.html"
        self.assertEqual(self.news.signup_template(),
                         "solrtraining_material/templates/signup_frappe.html")
        self.lms_form = None                        # no LMS to ask
        self.assertEqual(self.news.signup_template(),
                         "solrtraining_material/templates/signup_frappe.html")

    # ── who may be mailed ──────────────────────────────────────────────────────────
    def test_only_who_said_yes_and_has_logged_in_is_mailed(self):
        self.users.update({
            ANNA: {"enabled": 1, "st_course_news": 1, "last_login": "2026-12-01"},
            BO: {"enabled": 1, "st_course_news": 1, "last_login": None},      # never came
            "c@example.com": {"enabled": 0, "st_course_news": 1, "last_login": "2026-12-01"},
            "d@example.com": {"enabled": 1, "st_course_news": 0, "last_login": "2026-12-01"}})
        self.assertEqual(self.news.subscribers(), [ANNA])


class Wiring(unittest.TestCase):
    def test_the_hooks_name_what_exists(self):
        self.assertIn("solrtraining_material.news.install_fields", hooks.after_migrate)
        self.assertEqual(hooks.signup_form_template, "solrtraining_material.news.signup_template")
        overrides = hooks.override_whitelisted_methods
        self.assertEqual(overrides["lms.lms.user.sign_up"], "solrtraining_material.news.lms_sign_up")
        self.assertEqual(overrides["frappe.core.doctype.user.user.sign_up"],
                         "solrtraining_material.news.frappe_sign_up")
        source = (APP / "news.py").read_text()
        for path in [hooks.signup_form_template, *overrides.values(), *hooks.jinja["methods"],
                     *hooks.after_migrate]:
            module, name = path.rsplit(".", 1)
            if module == "solrtraining_material.news":
                self.assertRegex(source, rf"(?m)^def {name}\(")

    def test_the_forms_and_the_page_are_where_frappe_looks(self):
        for form, base in (("signup_lms.html", "lms/templates/signup-form.html"),
                           ("signup_frappe.html", "frappe/templates/signup.html")):
            text = (APP / "templates" / form).read_text()
            self.assertIn(f'{{% include "{base}" %}}', text)
            self.assertIn("solrtraining_material/templates/includes/course_news_signup.html", text)
        # /course-news: Frappe looks for the page's module under the name with "_"
        self.assertTrue((APP / "www" / "course-news.html").is_file())
        self.assertTrue((APP / "www" / "course_news.py").is_file())

    def test_the_box_sends_what_the_server_reads_and_is_never_ticked_for_the_student(self):
        box = (APP / "templates" / "includes" / "course_news_signup.html").read_text()
        source = (APP / "news.py").read_text()
        self.assertIn('SIGNUP_ARG = "course_news"', source)
        self.assertIn("{ course_news: 1 }", box)
        for method in ("lms.lms.user.sign_up", "frappe.core.doctype.user.user.sign_up"):
            self.assertIn(f'"{method}"', box)
        self.assertNotRegex(box, r"\.checked\s*=\s*true|defaultChecked|setAttribute\(\s*[\"']checked")

    def test_the_page_says_the_same_as_the_form(self):
        page = (APP / "www" / "course-news.html").read_text()
        self.assertIn("solrtraining_material.news.choose", page)
        self.assertIn('method: "POST"', page)
        self.assertEqual(len(re.findall("new or updated course", page)), 2)


if __name__ == "__main__":
    unittest.main()
