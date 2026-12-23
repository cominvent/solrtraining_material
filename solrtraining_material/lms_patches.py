"""TEMPORARY PATCHES to Frappe LMS, each carried only until upstream has the fix.

Every patch here says which issue it is for, which LMS versions need it and how to
remove it. Check this file on every LMS upgrade (cominvent/solrtraining-frappe).

PATCH: hide the course price from a student who is already enrolled
-------------------------------------------------------------------
Issue:   https://github.com/cominvent/solrtraining-frappe/issues/6
Problem: LMS v16.8.0 shows a paid course's price on its card and at the top of its
         page even to an enrolled student, as if they still had to pay.
How:     The pages print the `price` text of the API response. The endpoints below
         answer the browser through `override_whitelisted_methods` (hooks.py), and drop
         that text from courses the caller is enrolled in. Nothing else changes:
         `course_price` and `paid_course` stay, and checkout works out its own amount.
Remove:  LMS `develop` (read 2026-12-21) no longer prints it on the card, but still does
         on the course page. Once our image runs a release that has both fixed, delete
         this file, its entries in `override_whitelisted_methods` in hooks.py and
         tests/test_lms_patches.py.
"""
from __future__ import annotations

import frappe


def without_price_if_enrolled(course):
    if course and course.get("paid_course") and course.get("membership"):
        course["price"] = None
    return course


def _original(method: str, kwargs: dict):
    # frappe.call passes only the arguments the LMS method takes, so one that a later
    # LMS adds still gets through. The LMS's own rate limit and checks run as before.
    return frappe.call(method, **kwargs)


@frappe.whitelist(allow_guest=True)
def get_courses(**kwargs):
    return [without_price_if_enrolled(c) for c in _original("lms.lms.utils.get_courses", kwargs)]


@frappe.whitelist(allow_guest=True)
def get_course_details(**kwargs):
    return without_price_if_enrolled(_original("lms.lms.utils.get_course_details", kwargs))


@frappe.whitelist(allow_guest=True)
def get_batch_courses(**kwargs):
    return [without_price_if_enrolled(c)
            for c in _original("lms.lms.utils.get_batch_courses", kwargs)]


@frappe.whitelist(allow_guest=True)
def get_related_courses(**kwargs):
    return [without_price_if_enrolled(c)
            for c in _original("lms.lms.utils.get_related_courses", kwargs)]


@frappe.whitelist()
def get_program_details(**kwargs):
    program = _original("lms.lms.utils.get_program_details", kwargs)
    for course in program.get("courses") or []:
        without_price_if_enrolled(course)
    return program


@frappe.whitelist()
def get_my_courses(**kwargs):
    return [without_price_if_enrolled(c) for c in _original("lms.lms.api.get_my_courses", kwargs)]
