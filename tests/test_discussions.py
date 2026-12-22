"""Tests for who is mailed about a discussion post (cominvent/solrtraining-frappe#12).

Frappe and the LMS are stubbed, so these run anywhere:

    python3 -m pytest tests/ -q      (or: python3 tests/test_discussions.py)
"""
from __future__ import annotations

import html
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solrtraining_material import discussions  # noqa: E402

JAN, ANE, KARI = "jan@example.com", "ane@example.com", "kari@example.com"


class Mails(unittest.TestCase):
    def setUp(self):
        self.sent, self.errors = [], []
        self.instructors, self.mentioned = [JAN], []
        self.mail_off, self.mention_mail_off, self.disabled = set(), set(), set()
        self.about = "LMS Batch"

        def get_value(doctype, name, fields, as_dict=False):
            if doctype == "Discussion Topic":
                return SimpleNamespace(reference_doctype=self.about, reference_docname="tromso")
            if doctype == "LMS Batch":
                return "Tromsø"
            if isinstance(name, dict):
                return None if name["name"] in self.disabled else name["name"]
            return SimpleNamespace(full_name="Kari", email=name)

        def module(name, **attrs):
            m = types.ModuleType(name)
            vars(m).update(attrs)
            return m

        settings = "frappe.desk.doctype.notification_settings.notification_settings"
        frappe = module(
            "frappe", db=SimpleNamespace(get_value=get_value),
            get_all=lambda *a, **k: list(self.instructors),
            render_template=lambda text, args: args["content"] + args["link"],
            sendmail=lambda **k: self.sent.append(k),
            log_error=lambda **k: self.errors.append(k["title"]))
        stubs = {
            "frappe": frappe,
            "frappe.utils": module("frappe.utils", escape_html=html.escape,
                                   get_url=lambda p: "https://lms" + p),
            settings: module(
                settings, is_email_notifications_enabled=lambda u: u not in self.mail_off,
                is_email_notifications_enabled_for_type=lambda u, t: u not in self.mention_mail_off),
            "lms.lms.utils": module("lms.lms.utils", get_lms_route=lambda p: "/lms/" + p,
                                    get_mention_recipients=lambda doc, topic: self.mentioned),
        }
        for name in list(stubs):        # importing a.b.c looks up a and a.b first
            while "." in name:
                name = name.rpartition(".")[0]
                stubs.setdefault(name, module(name))
        patch = mock.patch.dict(sys.modules, stubs)
        patch.start()
        self.addCleanup(patch.stop)
        self.frappe = frappe

    def post(self, owner=KARI):
        discussions.mail_instructors(
            SimpleNamespace(name="R1", topic="T1", owner=owner, reply="<p>Why?</p>"))
        return [m["recipients"] for m in self.sent]

    def test_a_students_post_goes_to_the_instructor(self):
        self.assertEqual(self.post(), [JAN])
        mail = self.sent[0]
        self.assertEqual(mail["subject"], "Kari wrote in the discussion of Tromsø")
        self.assertEqual(mail["reply_to"], KARI)
        self.assertEqual(mail["message"], "<p>Why?</p>https://lms/lms/batches/tromso#discussions")
        self.assertEqual(self.errors, [])

    def test_each_instructor_gets_one_mail_but_not_the_writer(self):
        self.instructors = [JAN, ANE, JAN]
        self.assertEqual(self.post(), [JAN, ANE])
        self.sent.clear()
        self.assertEqual(self.post(owner=JAN), [ANE])

    def test_not_to_a_disabled_user_nor_one_who_turned_mail_off(self):
        self.instructors = [JAN, ANE]
        self.disabled, self.mail_off = {JAN}, {ANE}
        self.assertEqual(self.post(), [])

    def test_a_mention_is_mailed_by_frappe_unless_that_is_off(self):
        self.mentioned = [JAN]
        self.assertEqual(self.post(), [])
        self.mention_mail_off = {JAN}
        self.assertEqual(self.post(), [JAN])

    def test_a_lesson_discussion_is_left_alone(self):
        self.about = "Course Lesson"
        self.assertEqual(self.post(), [])

    def test_a_mail_that_fails_is_logged_and_does_not_stop_the_post(self):
        self.frappe.sendmail = mock.Mock(side_effect=RuntimeError("no mail account"))
        self.post()
        self.assertEqual(self.errors, ["No mail to the instructors about discussion post R1"])


class Hook(unittest.TestCase):
    def test_runs_after_every_new_post(self):
        from solrtraining_material import hooks
        self.assertEqual(hooks.doc_events["Discussion Reply"]["after_insert"],
                         "solrtraining_material.discussions.mail_instructors")


if __name__ == "__main__":
    unittest.main()
