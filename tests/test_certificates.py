"""Tests for who gets a delivery's certificate of training (cominvent/solrtraining.com#293).

`certificates.due` has no Frappe in it, and Frappe is stubbed for the rest, so these
run anywhere:

    python3 -m pytest tests/ -q      (or: python3 tests/test_certificates.py)
"""
from __future__ import annotations

import json
import re
import sys
import types
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solrtraining_material import certificates, hooks  # noqa: E402

APP = ROOT / "solrtraining_material" / "solrtraining_material"
ANNA, BO, STAFF = "anna@example.com", "bo@example.com", "jan@example.com"


def sub(member, pct, mark=70):
    return {"member": member, "percentage": pct, "passing_percentage": mark}


class Due(unittest.TestCase):
    def test_a_student_who_passed_gets_one(self):
        self.assertEqual(certificates.due([sub(ANNA, 80), sub(BO, 60)], [ANNA, BO], []), [ANNA])

    def test_exactly_the_pass_mark_passes(self):
        self.assertEqual(certificates.due([sub(ANNA, 70)], [ANNA], []), [ANNA])

    def test_a_second_attempt_that_passes_counts_and_only_once(self):
        subs = [sub(ANNA, 50), sub(ANNA, 75), sub(ANNA, 90)]
        self.assertEqual(certificates.due(subs, [ANNA], []), [ANNA])

    def test_nobody_gets_a_second_certificate(self):
        self.assertEqual(certificates.due([sub(ANNA, 80)], [ANNA], [ANNA]), [])

    def test_a_pass_from_outside_the_batch_earns_nothing(self):
        self.assertEqual(certificates.due([sub(STAFF, 100)], [ANNA], []), [])

    def test_a_submission_without_a_pass_mark_is_held_to_the_quizs(self):
        self.assertEqual(certificates.due([sub(ANNA, 60, 0)], [ANNA], [], 70), [])
        self.assertEqual(certificates.due([sub(ANNA, 70, 0)], [ANNA], [], 70), [ANNA])

    def test_in_the_order_they_passed(self):
        subs = [sub(BO, 90), sub(ANNA, 90)]
        self.assertEqual(certificates.due(subs, [ANNA, BO], []), [BO, ANNA])


class WithFrappe(unittest.TestCase):
    """A site with one batch, `tromso`, whose exam is the quiz `exam`."""

    def setUp(self):
        self.queued, self.errors, self.inserted, self.user = [], [], [], ["anna"]
        self.config = {"tromso": SimpleNamespace(batch="tromso", exam="exam", template="T",
                                                 enabled=1)}
        self.submissions = [sub(ANNA, 80), sub(BO, 40)]
        self.enrolled, self.certified = [ANNA, BO], []
        self.refuse = set()
        test = self

        def exists(doctype, name):
            if doctype == certificates.DOCTYPE:
                return any(c.exam == name["exam"] and c.enabled for c in test.config.values())
            return doctype == "LMS Batch" and name == "tromso"

        def get_value(doctype, name, fields, as_dict=False):
            if doctype == "LMS Quiz":
                return 70
            return test.config.get(name)

        def get_all(doctype, filters=None, fields=None, pluck=None, order_by=None):
            if doctype == certificates.DOCTYPE:
                return [n for n, c in test.config.items() if c.enabled
                        and filters.get("exam", c.exam) == c.exam]
            return {"LMS Quiz Submission": test.submissions,
                    "LMS Batch Enrollment": test.enrolled,
                    "LMS Certificate": test.certified}[doctype]

        class Doc:
            def __init__(self, values):
                self.values = values

            def insert(self, ignore_permissions=False):
                if self.values["member"] in test.refuse:
                    raise RuntimeError("already certified")
                test.inserted.append(self.values)

        frappe = types.ModuleType("frappe")
        vars(frappe).update(
            db=SimpleNamespace(exists=exists, get_value=get_value, commit=lambda: None,
                               rollback=lambda: None),
            get_all=get_all, get_doc=Doc,
            enqueue=lambda method, **k: self.queued.append((method, k)),
            set_user=lambda u: self.user.append(u),
            log_error=lambda **k: self.errors.append(k["title"]))
        utils = types.ModuleType("frappe.utils")
        utils.nowdate = lambda: "2027-03-03"
        patch = mock.patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils})
        patch.start()
        self.addCleanup(patch.stop)

    def submit(self, pct, quiz="exam", mark=70):
        certificates.on_submission(SimpleNamespace(
            name="S1", quiz=quiz, member=ANNA, percentage=pct, passing_percentage=mark))

    def test_a_passed_exam_queues_the_job_and_issues_nothing_itself(self):
        self.submit(80)
        (method, kw), = self.queued
        self.assertEqual(method, "solrtraining_material.certificates.issue_for_exam")
        self.assertEqual((kw["quiz"], kw["enqueue_after_commit"]), ("exam", True))
        self.assertEqual(self.inserted, [])

    def test_a_failed_exam_and_any_other_quiz_queue_nothing(self):
        self.submit(60)
        self.submit(100, quiz="a-chapter-quiz")
        self.assertEqual(self.queued, [])

    def test_a_batch_switched_off_queues_and_issues_nothing(self):
        self.config["tromso"].enabled = 0
        self.submit(100)
        self.assertEqual(self.queued, [])
        self.assertEqual(certificates.issue("tromso"), [])

    def test_an_error_never_costs_the_submission(self):
        sys.modules["frappe"].db.exists = lambda *a: 1 / 0
        self.submit(100)
        self.assertEqual(self.errors, ["Certificate not queued for quiz submission S1"])

    def test_the_job_runs_as_administrator_and_issues_the_batchs_certificate(self):
        certificates.issue_for_exam("exam")
        self.assertEqual(self.user[-1], "Administrator")
        self.assertEqual(self.inserted, [{
            "doctype": "LMS Certificate", "member": ANNA, "batch_name": "tromso",
            "template": "T", "issue_date": "2027-03-03", "published": 1}])

    def test_the_hourly_job_issues_what_is_due_and_no_more(self):
        self.certified = [ANNA]
        self.submissions.append(sub(BO, 90))
        certificates.run()
        self.assertEqual([d["member"] for d in self.inserted], [BO])

    def test_one_refused_certificate_does_not_stop_the_others(self):
        self.submissions = [sub(ANNA, 80), sub(BO, 80)]
        self.refuse = {ANNA}
        self.assertEqual(certificates.issue("tromso"), [BO])
        self.assertEqual(self.errors, ["Certificate not issued in tromso"])


class Wiring(unittest.TestCase):
    def test_the_hooks_name_functions_that_exist(self):
        self.assertEqual(hooks.doc_events["LMS Quiz Submission"]["on_update"],
                         "solrtraining_material.certificates.on_submission")
        self.assertIn("solrtraining_material.certificates.run", hooks.scheduler_events["hourly"])
        self.assertIn("solrtraining_material.certificates.install_certificate_mail",
                      hooks.after_migrate)
        self.assertIn("solrtraining_material.mails.instructor", hooks.jinja["methods"])
        self.assertIn(certificates.DOCTYPE, hooks.ignore_links_on_delete)
        for name in ("on_submission", "issue_for_exam", "run", "install_certificate_mail"):
            self.assertTrue(callable(getattr(certificates, name)))

    def test_the_doctype_has_the_fields_the_job_and_the_sync_use(self):
        d = json.loads((APP / "doctype" / "delivery_certificate"
                        / "delivery_certificate.json").read_text())
        fields = {f["fieldname"]: f for f in d["fields"]}
        self.assertEqual(d["name"], certificates.DOCTYPE)
        self.assertEqual(d["autoname"], "field:batch")
        self.assertEqual([f["fieldname"] for f in d["fields"]], d["field_order"])
        for name, options in (("batch", "LMS Batch"), ("exam", "LMS Quiz"),
                              ("template", "Print Format")):
            self.assertEqual((fields[name]["options"], fields[name]["reqd"]), (options, 1))
        # solrtraining.com's course-src/certificate.py writes these; keep the two in step
        self.assertLessEqual({"delivery", "enabled", "training", "scope", "modules"}, set(fields))

    @unittest.skipUnless(find_spec("jinja2"), "needs jinja2, which Frappe has")
    def test_the_mail(self):
        from jinja2 import DebugUndefined
        from jinja2.sandbox import SandboxedEnvironment
        env = SandboxedEnvironment(undefined=DebugUndefined)

        def mail(**args):
            html = env.from_string(certificates.MAIL_FILE.read_text()).render(
                member_name="Anna <b>", name="abc123", template="Certificate of training",
                instructor=lambda batch: {"name": "Kari", "email": "kari@example.com"},
                frappe=SimpleNamespace(utils=SimpleNamespace(get_url=lambda p: "https://lms" + p)),
                **args)
            self.assertNotRegex(html, r"\{\{|\}\}|\{%")
            return " ".join(re.sub(r"<[^>]+>", "", html).split()), html

        text, html = mail(batch_name="tromso", batch_title="Tromsø & Solr", course_title="")
        self.assertEqual(text, (
            "Hi Anna &lt;b&gt;, You have passed the exam of Tromsø &amp; Solr. Congratulations! "
            "Your certificate of training is ready: Download the certificate (PDF) You need "
            "to be logged in to open it. It is also on your profile page on the site. "
            "Kari, Solrtraining.com"))
        self.assertIn('href="https://lms/api/method/frappe.utils.print_format.download_pdf'
                      '?doctype=LMS+Certificate&name=abc123'
                      '&format=Certificate%20of%20training&no_letterhead=1"', html)
        self.assertNotRegex(text, "(?i)certified|batch")
        text, _ = mail(batch_name=None, batch_title="", course_title="D1")
        self.assertIn("You have completed D1.", text)
        self.assertTrue(text.endswith("on the site. Solrtraining.com"), text)
        # the question about news of new courses: only to who has not said yes
        news = {"course_news_wanted": lambda user: user == "yes@example.com",
                "course_news_link": lambda user: "https://lms/course-news?user=" + user}
        text, html = mail(batch_name=None, batch_title="", course_title="D1", **news,
                          doc=SimpleNamespace(member="no@example.com"))
        self.assertIn("Would you like an e-mail when a new or updated course is released? "
                      "It is off until you say yes: Yes, tell me about new courses", text)
        self.assertIn('href="https://lms/course-news?user=no@example.com"', html)
        text, _ = mail(batch_name=None, batch_title="", course_title="D1", **news,
                       doc=SimpleNamespace(member="yes@example.com"))
        self.assertNotIn("Would you like", text)
        subject = env.from_string(certificates.MAIL_SUBJECT).render(
            batch_title="", course_title="D1")
        self.assertEqual(subject, "Your certificate of training: D1")


if __name__ == "__main__":
    unittest.main()
