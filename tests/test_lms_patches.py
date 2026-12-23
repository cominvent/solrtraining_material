"""Tests for the temporary patches to Frappe LMS (cominvent/solrtraining-frappe#6).

    python3 -m pytest tests/ -q      (or: python3 tests/test_lms_patches.py)
"""
from __future__ import annotations

import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solrtraining_material import hooks  # noqa: E402

GUEST_OK = {"get_courses", "get_course_details", "get_batch_courses", "get_related_courses"}


def course(**fields):
    return {"name": "d1", "paid_course": 1, "price": "$149", "course_price": 149,
            "membership": None, **fields}


ENROLLED = {"membership": {"progress": 0}}


class HidePriceWhenEnrolled(unittest.TestCase):
    def setUp(self):
        self.response = None
        self.calls = []
        self.guest = set()

        def whitelist(allow_guest=False):
            def mark(fn):
                if allow_guest:
                    self.guest.add(fn.__name__)
                return fn
            return mark

        def call(method, **kwargs):
            self.calls.append((method, kwargs))
            return self.response

        stub = types.ModuleType("frappe")
        stub.whitelist, stub.call = whitelist, call
        # Only while this module is imported: the other tests have their own stub.
        with mock.patch.dict(sys.modules, {"frappe": stub}):
            sys.modules.pop("solrtraining_material.lms_patches", None)
            self.patches = importlib.import_module("solrtraining_material.lms_patches")

    def answer(self, endpoint, response, **kwargs):
        self.response = response
        return getattr(self.patches, endpoint)(**kwargs)

    def test_an_enrolled_student_gets_no_price(self):
        got = self.answer("get_course_details", course(**ENROLLED), course="d1")
        self.assertIsNone(got["price"])
        self.assertEqual((got["paid_course"], got["course_price"]), (1, 149))

    def test_everyone_else_still_sees_it(self):
        self.assertEqual(self.answer("get_course_details", course())["price"], "$149")

    def test_the_price_of_a_certificate_stays(self):
        free = course(paid_course=0, paid_certificate=1, **ENROLLED)
        self.assertEqual(self.answer("get_course_details", free)["price"], "$149")

    def test_lists_are_patched_course_by_course(self):
        for endpoint in ("get_courses", "get_batch_courses", "get_related_courses",
                         "get_my_courses"):
            with self.subTest(endpoint):
                got = self.answer(endpoint, [course(**ENROLLED), course()])
                self.assertEqual([c["price"] for c in got], [None, "$149"])

    def test_the_courses_of_a_program(self):
        got = self.answer("get_program_details", {"courses": [course(**ENROLLED), course()]})
        self.assertEqual([c["price"] for c in got["courses"]], [None, "$149"])

    def test_a_course_the_caller_may_not_see_stays_empty(self):
        self.assertEqual(self.answer("get_course_details", {}), {})
        self.assertEqual(self.answer("get_my_courses", [{}]), [{}])

    def test_every_override_calls_the_method_it_replaces(self):
        for original, override in hooks.override_whitelisted_methods.items():
            with self.subTest(original):
                module, endpoint = override.rsplit(".", 1)
                if module != "solrtraining_material.lms_patches":
                    continue            # lab_button.py has its own test
                self.calls.clear()
                self.answer(endpoint, {} if endpoint.endswith("details") else [], course="d1")
                self.assertEqual(self.calls, [(original, {"course": "d1"})])

    def test_guests_reach_only_what_the_lms_opens_to_them(self):
        self.assertEqual(self.guest, GUEST_OK)


if __name__ == "__main__":
    unittest.main()
