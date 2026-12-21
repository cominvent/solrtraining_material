"""Tests for what the reminder job sends, and when (cominvent/solrtraining-frappe#24).

`reminders.due` has no Frappe in it, so these run anywhere:

    python3 -m pytest tests/ -q      (or: python3 tests/test_reminders.py)
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solrtraining_material import reminders  # noqa: E402

OSLO = ZoneInfo("Europe/Oslo")
APP = ROOT / "solrtraining_material" / "solrtraining_material"


def at(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s).replace(tzinfo=OSLO)


# A delivery like Tromsø: pre-course, two classroom days, a live class later.
BATCH = {"name": "tromso", "title": "Tromsø", "timezone": "Europe/Oslo",
         "start_time": dt.timedelta(hours=9)}
CFG = {"first_day": "2027-02-17", "precourse_courses": ["d1"],
       "classroom_day": 1, "classroom_day_days_before": 1, "classroom_day_at": "16:00:00",
       "live_class": 1, "live_class_hours_before": 2,
       "precourse_not_started": 1, "precourse_not_started_days_after_enrolment": 7,
       "precourse_not_completed": 1, "precourse_not_completed_days_before_day_1": 5}
# the pre-course row on its start date, two classroom days, and a Zoom day with chapters
DAYS = ["2027-01-27", "2027-02-17", "2027-02-17", "2027-02-18", "2027-02-24"]
CLASSES = [{"name": "LC1", "title": "Zoom 1", "date": "2027-02-24",
            "time": dt.timedelta(hours=13), "join_url": "https://zoom.us/j/1"}]
ANNA = {"member": "anna@example.com", "member_name": "Anna",
        "enrolled": at("2027-01-20T10:00")}
BO = {"member": "bo@example.com", "member_name": "Bo", "enrolled": at("2027-02-15T10:00")}


def due(now, students=(ANNA,), progress=None, cfg=None, sent=frozenset()):
    return reminders.due(cfg or CFG, BATCH, DAYS, CLASSES, list(students), progress or {},
                         now, sent)


def rules(out):
    return sorted((m["rule"], m["occasion"], m["member"]) for m in out)


class ClassroomDays(unittest.TestCase):
    def test_the_afternoon_before_each_classroom_day_and_not_before(self):
        self.assertEqual(rules(due(at("2027-02-16T15:59"), progress={(ANNA["member"], "d1"): 100})), [])
        out = due(at("2027-02-16T16:00"), progress={(ANNA["member"], "d1"): 100})
        self.assertEqual(rules(out), [("classroom_day", "2027-02-17", ANNA["member"])])
        self.assertEqual(out[0]["starts"], at("2027-02-17T09:00"))
        self.assertEqual(out[0]["when_text"], "Wednesday 17 February at 09:00")

    def test_never_for_the_pre_course_row_nor_a_live_class_day(self):
        done = {(ANNA["member"], "d1"): 100}
        self.assertEqual(rules(due(at("2027-01-26T17:00"), progress=done)), [])
        self.assertEqual([r for r in rules(due(at("2027-02-23T17:00"), progress=done))
                          if r[0] == "classroom_day"], [])

    def test_not_once_the_day_has_begun(self):
        done = {(ANNA["member"], "d1"): 100}
        self.assertEqual(rules(due(at("2027-02-17T09:00"), progress=done)), [])

    def test_sent_once(self):
        done = {(ANNA["member"], "d1"): 100}
        key = due(at("2027-02-16T16:00"), progress=done)[0]["key"]
        self.assertEqual(due(at("2027-02-16T16:15"), progress=done, sent={key}), [])


class LiveClasses(unittest.TestCase):
    def test_two_hours_before_with_the_join_link(self):
        done = {(ANNA["member"], "d1"): 100}
        self.assertEqual(due(at("2027-02-24T10:59"), progress=done), [])
        out = due(at("2027-02-24T11:00"), progress=done)
        self.assertEqual(rules(out), [("live_class", "LC1", ANNA["member"])])
        self.assertEqual(out[0]["join_url"], "https://zoom.us/j/1")
        self.assertEqual(due(at("2027-02-24T13:00"), progress=done), [])


class Daytime(unittest.TestCase):
    """Mails go out from 08:00 until 20:00 on the batch's clock."""

    def sends(self, time, hours=2):
        """The hourly runs that would send a class's reminder, as 'day hour'."""
        cls = [{**CLASSES[0], "time": time}]
        cfg = {**CFG, "live_class_hours_before": hours, "classroom_day": 0,
               "precourse_not_started": 0, "precourse_not_completed": 0}
        runs = [at("2027-02-23T00:00") + dt.timedelta(hours=h) for h in range(48)]
        return [f"{r:%d %H}" for r in runs
                if reminders.due(cfg, BATCH, DAYS, cls, [ANNA], {}, r)]

    def test_the_first_run_that_sends(self):
        for time, first in (("13:00", "24 11"), ("09:00", "24 08"),   # due 07:00: waits
                            ("08:00", "23 19"), ("08:30", "23 19"),   # too early to wait
                            ("21:30", "24 19"), ("22:00", "24 19")):  # no run after 19:00
            self.assertEqual(self.sends(time)[0], first, time)

    def test_never_at_night(self):
        for time in ("06:00", "08:00", "13:00", "23:00"):
            for hours in (1, 2, 12, 24):
                sends = self.sends(time, hours)
                self.assertTrue(sends, (time, hours))
                self.assertTrue(all(8 <= int(s[-2:]) < 20 for s in sends), sends)

    def test_the_batchs_clock_decides_not_the_servers(self):
        batch = {**BATCH, "timezone": "America/New_York"}
        # 09:00 in Oslo is 03:00 in New York
        self.assertEqual(reminders.due(CFG, batch, DAYS, CLASSES, [ANNA], {},
                                       at("2027-01-28T09:00")), [])
        self.assertTrue(reminders.due(CFG, batch, DAYS, CLASSES, [ANNA], {},
                                      at("2027-01-28T15:00")))

    def test_a_nudge_that_falls_due_at_night_waits_for_the_morning(self):
        late = {**ANNA, "enrolled": at("2027-01-20T23:30")}
        self.assertEqual(due(at("2027-01-27T23:45"), students=[late]), [])
        self.assertEqual(due(at("2027-01-28T07:59"), students=[late]), [])
        self.assertEqual(len(due(at("2027-01-28T08:00"), students=[late])), 1)


class PreCourse(unittest.TestCase):
    def test_not_started_seven_days_after_enrolment(self):
        self.assertEqual(rules(due(at("2027-01-27T09:59"))), [])
        self.assertEqual(rules(due(at("2027-01-27T10:00"))),
                         [("precourse_not_started", "precourse", ANNA["member"])])

    def test_not_started_at_once_when_day_1_is_nearer(self):
        out = due(at("2027-02-15T10:00"), students=[BO])
        self.assertIn(("precourse_not_started", "precourse", BO["member"]), rules(out))

    def test_a_student_who_has_started_gets_no_not_started_nudge(self):
        out = due(at("2027-01-28T10:00"), progress={(ANNA["member"], "d1"): 10})
        self.assertEqual(rules(out), [])

    def test_not_completed_five_days_before_day_1_to_those_not_done(self):
        out = due(at("2027-02-12T09:00"), students=[ANNA, BO],
                  progress={(ANNA["member"], "d1"): 100, (BO["member"], "d1"): 40})
        self.assertEqual([r for r in rules(out) if r[0] == "precourse_not_completed"],
                         [("precourse_not_completed", "precourse", BO["member"])])

    def test_nothing_after_day_1_has_begun(self):
        out = due(at("2027-02-17T09:00"))
        self.assertEqual([r for r in rules(out) if r[0].startswith("precourse")], [])


class Rules(unittest.TestCase):
    def test_a_rule_that_is_off_sends_nothing(self):
        off = {**CFG, **{r: 0 for r in reminders.RULES}}
        for when in ("2027-01-27T10:00", "2027-02-12T09:00", "2027-02-16T16:00",
                     "2027-02-24T11:00"):
            self.assertEqual(due(at(when), cfg=off), [])

    def test_time_fields_in_every_spelling(self):
        for v in ("16:00", "16:00:00", dt.timedelta(hours=16), dt.time(16, 0)):
            self.assertEqual(reminders.as_time(v), dt.time(16, 0))


class Shipped(unittest.TestCase):
    """The doctypes and notifications this app installs on migrate."""

    def test_a_notification_per_rule_reading_only_fields_the_log_has(self):
        sent = json.loads((APP / "doctype/delivery_reminder_sent/delivery_reminder_sent.json")
                          .read_text())
        fields = {f["fieldname"] for f in sent["fields"]}
        self.assertEqual(set(json.loads(json.dumps(reminders.RULES))),
                         set(next(f for f in sent["fields"] if f["fieldname"] == "rule")
                             ["options"].split("\n")))
        seen = set()
        for path in (APP / "notification").glob("*/*.json"):
            n = json.loads(path.read_text())
            self.assertEqual((n["document_type"], n["event"], n["is_standard"]),
                             ("Delivery Reminder Sent", "New", 1))
            # Frappe 16 checks `condition` only when condition_type says Python; left
            # out, every notification fired for every rule (seen on a local site).
            self.assertEqual(n["condition_type"], "Python")
            self.assertEqual(n["recipients"], [{"receiver_by_document_field": "member"}])
            seen.add(n["condition"].split('"')[1])
            text = n["subject"] + path.with_suffix(".md").read_text()
            import re
            used = set(re.findall(r"doc\.(\w+)", text))
            self.assertLessEqual(used, fields, path.name)
            self.assertEqual(path.with_suffix(".md").read_text(), n["message"])
        self.assertEqual(seen, set(reminders.RULES))

    def test_the_job_fills_every_field_the_mails_use(self):
        out = due(at("2027-02-24T11:00"), progress={(ANNA["member"], "d1"): 100})[0]
        for f in ("member", "member_name", "occasion_title", "when_text", "day_text",
                  "weekday_text", "join_url", "key", "rule", "starts"):
            self.assertIn(f, out)


if __name__ == "__main__":
    unittest.main()
