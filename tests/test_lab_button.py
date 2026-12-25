"""Tests for hiding the lab download button from students who have the batch's zip.

    python3 -m pytest tests/ -q      (or: python3 tests/test_lab_button.py)
"""
from __future__ import annotations

import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solrtraining_material import hooks  # noqa: E402

ZIP = ('<a href="/material/faceting/lab-faceting.zip" style="color:#fff" download>'
       '⬇&nbsp;&nbsp;Download the lab bundle (zip)</a>')
PAGE = '<a href="/material/faceting/lab.html" style="color:#082b50">Open the lab instructions</a>'
MANIFEST = {
    "faceting": {"courses": ["f1"]},
    "labs-tromso": {"delivery": "tromso", "chapters": ["faceting", "install"]},
    "labs-oslo": {"delivery": "oslo", "chapters": ["install"]},
}


def para(text):
    return {"id": "p1", "type": "paragraph", "data": {"text": text}}


def lesson(*blocks, **fields):
    return {"name": "l1", "title": "Lab", "body": f"<p>{ZIP}</p><p>{PAGE}</p>",
            "content": json.dumps({"time": 0, "blocks": list(blocks) or [para(ZIP + PAGE)]}),
            **fields}


class LabButton(unittest.TestCase):
    def setUp(self):
        self.calls, self.errors, self.guest = [], [], set()
        self.response = None

        def whitelist(allow_guest=False):
            def mark(fn):
                if allow_guest:
                    self.guest.add(fn.__name__)
                return fn
            return mark

        def call(method, **kwargs):
            self.calls.append((method, kwargs))
            return self.response

        self.frappe = stub = types.ModuleType("frappe")
        stub.whitelist, stub.call = whitelist, call
        stub.session = types.SimpleNamespace(user="kari@example.com")
        stub.get_traceback = lambda: "traceback"
        stub.log_error = lambda *a: self.errors.append(a)
        # Only while the module is imported: the other tests have their own stub.
        with mock.patch.dict(sys.modules, {"frappe": stub}):
            for name in ("renderer", "lab_button"):
                sys.modules.pop(f"solrtraining_material.{name}", None)
            self.mod = importlib.import_module("solrtraining_material.lab_button")
        sys.modules.pop("solrtraining_material.renderer", None)
        self.deliveries, self.manifest = {"tromso"}, MANIFEST
        self.seen = []
        self.mod.load_manifest = lambda version="": self.seen.append(version) or self.manifest
        self.mod.in_delivery = lambda d: d in self.deliveries

    def get(self, response):
        self.response = response
        return self.mod.get_lesson(course="f1", chapter=1, lesson=2)

    def texts(self, response):
        return [b["data"].get("text") for b in json.loads(self.get(response)["content"])["blocks"]]

    def test_a_student_with_the_lab_in_the_batch_zip_sees_only_the_instructions(self):
        self.assertEqual(self.texts(lesson()), [PAGE])
        self.assertEqual(self.response["body"], f"<p></p><p>{PAGE}</p>")

    def test_everyone_else_keeps_the_button(self):
        for deliveries in (set(), {"oslo"}):        # no batch; a batch without this lab
            with self.subTest(deliveries):
                self.deliveries = deliveries
                self.assertEqual(self.get(lesson()), lesson())

    def test_a_manifest_without_the_list_hides_nothing(self):
        self.manifest = {"labs-tromso": {"delivery": "tromso"}}
        self.assertEqual(self.get(lesson()), lesson())

    def test_a_paragraph_with_only_the_button_goes_and_the_rest_stays(self):
        quiz = {"id": "q", "type": "quiz", "data": {"quiz": "q1"}}
        self.assertEqual(self.texts(lesson(para("Intro"), para(ZIP), quiz)), ["Intro", None])

    def test_a_full_address_is_the_same_link(self):
        full = ZIP.replace('"/material', '"https://lms.solrtraining.com/material')
        self.assertEqual(self.texts(lesson(para(full + PAGE))), [PAGE])

    def test_a_link_under_a_solr_version_folder_is_the_same_link(self):
        """solrtraining.com, decision 204: /material/solr10/<chapter>/lab-<chapter>.zip.
        The zip is looked for in that version's manifest."""
        versioned = ZIP.replace("/material/faceting/", "/material/solr10/faceting/")
        self.assertEqual(self.texts(lesson(para(versioned + PAGE), body=f"<p>{versioned}</p>")),
                         [PAGE])
        self.assertEqual(self.response["body"], "<p></p>")
        self.assertEqual(set(self.seen), {"solr10"})

    def test_other_links_are_left_alone(self):
        other = '<a href="/material/labs-tromso/solrtraining-labs.zip">All labs</a>'
        self.assertEqual(self.texts(lesson(para(other + PAGE + ZIP))), [other + PAGE])

    def test_a_guest_gets_the_lms_answer(self):
        self.frappe.session.user = "Guest"
        self.assertEqual(self.get(lesson()), lesson())

    def test_answers_without_a_lesson_pass_through(self):
        for answer in ({}, {"no_preview": 1, "title": "Lab"}, {"locked": 1}):
            with self.subTest(answer):
                self.assertEqual(self.get(dict(answer)), answer)
        self.assertEqual(self.errors, [])

    def test_a_failure_shows_the_lesson_as_it_was(self):
        def broken(_):
            raise RuntimeError
        self.mod.in_delivery = broken
        self.assertEqual(self.get(lesson()), lesson())
        self.assertEqual(self.get(lesson(content="not json")), lesson(content="not json"))
        self.assertEqual(len(self.errors), 2)

    def test_it_stands_in_for_the_lms_method(self):
        self.assertEqual(hooks.override_whitelisted_methods["lms.lms.utils.get_lesson"],
                         "solrtraining_material.lab_button.get_lesson")
        self.get(lesson())
        self.assertEqual(self.calls, [("lms.lms.utils.get_lesson",
                                       {"course": "f1", "chapter": 1, "lesson": 2})])
        self.assertEqual(self.guest, {"get_lesson"})     # free preview lessons


if __name__ == "__main__":
    unittest.main()
