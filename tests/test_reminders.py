"""Tests for what the reminder job sends, and when (cominvent/solrtraining-frappe#24).

`reminders.due` has no Frappe in it, so these run anywhere:

    python3 -m pytest tests/ -q      (or: python3 tests/test_reminders.py)
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solrtraining_material import mails, reminders  # noqa: E402

OSLO = ZoneInfo("Europe/Oslo")
APP = ROOT / "solrtraining_material" / "solrtraining_material"
MAIL_LIBS = all(find_spec(m) for m in ("babel", "jinja2"))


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
ROWS = [{"date": d, "start_time": dt.timedelta(hours=h)} for d, h in (
    ("2027-01-27", 9), ("2027-02-17", 13), ("2027-02-17", 9), ("2027-02-18", 9),
    ("2027-02-24", 13))]
CLASSES = [{"name": "LC1", "title": "Zoom 1", "date": "2027-02-24",
            "time": dt.timedelta(hours=13), "join_url": "https://zoom.us/j/1"}]
ANNA = {"member": "anna@example.com", "member_name": "Anna",
        "enrolled": at("2027-01-20T10:00")}
BO = {"member": "bo@example.com", "member_name": "Bo", "enrolled": at("2027-02-15T10:00")}


def due(now, students=(ANNA,), progress=None, cfg=None, sent=frozenset()):
    return reminders.due(cfg or CFG, BATCH, ROWS, CLASSES, list(students), progress or {},
                         now, sent)


def rules(out):
    return sorted((m["rule"], m["occasion"], m["member"]) for m in out)


class ClassroomDays(unittest.TestCase):
    def test_the_afternoon_before_each_classroom_day_and_not_before(self):
        self.assertEqual(rules(due(at("2027-02-16T15:59"), progress={(ANNA["member"], "d1"): 100})), [])
        out = due(at("2027-02-16T16:00"), progress={(ANNA["member"], "d1"): 100})
        self.assertEqual(rules(out), [("classroom_day", "2027-02-17", ANNA["member"])])
        self.assertEqual(out[0]["starts"], at("2027-02-17T09:00"))

    def test_never_for_the_pre_course_row_nor_a_live_class_day(self):
        done = {(ANNA["member"], "d1"): 100}
        self.assertEqual(rules(due(at("2027-01-26T17:00"), progress=done)), [])
        self.assertEqual([r for r in rules(due(at("2027-02-23T17:00"), progress=done))
                          if r[0] == "classroom_day"], [])

    def test_a_live_class_moved_by_hand_does_not_make_its_day_a_classroom_day(self):
        # Its timetable row stays at 13:00 when the class moves to 15:00.
        moved = {**CLASSES[0], "time": dt.timedelta(hours=15)}
        out = reminders.due(CFG, BATCH, ROWS, [moved], [ANNA],
                            {(ANNA["member"], "d1"): 100}, at("2027-02-23T17:00"))
        self.assertEqual(rules(out), [])

    def test_not_once_the_day_has_begun(self):
        done = {(ANNA["member"], "d1"): 100}
        self.assertEqual(rules(due(at("2027-02-17T09:00"), progress=done)), [])

    def test_sent_once(self):
        done = {(ANNA["member"], "d1"): 100}
        key = due(at("2027-02-16T16:00"), progress=done)[0]["key"]
        self.assertEqual(due(at("2027-02-16T16:15"), progress=done, sent={key}), [])


    def test_a_day_that_starts_later_says_so(self):
        rows = [{"date": "2027-02-17", "start_time": "10:30:00"}]
        out = reminders.due(CFG, BATCH, rows, [], [ANNA], {(ANNA["member"], "d1"): 100},
                            at("2027-02-17T09:15"))
        self.assertEqual([m["starts"] for m in out], [at("2027-02-17T10:30")])

    def test_without_a_first_day_nothing_is_guessed(self):
        # the first row is the pre-course: it must not be called a day in class
        cfg = {**CFG, "first_day": None}
        for when in ("2027-01-26T17:00", "2027-02-12T09:00", "2027-02-16T16:00"):
            self.assertEqual(due(at(when), cfg=cfg), [])
        self.assertEqual(len(due(at("2027-02-24T11:00"), cfg=cfg)), 1)


class LiveClasses(unittest.TestCase):
    DONE = {(ANNA["member"], "d1"): 100}

    def test_a_class_moved_after_its_reminder_is_reminded_again(self):
        sent = {due(at("2027-02-24T11:00"), progress=self.DONE)[0]["key"]}
        moved = [{**CLASSES[0], "date": "2027-02-25"}]
        out = reminders.due(CFG, BATCH, ROWS, moved, [ANNA], self.DONE,
                            at("2027-02-25T11:00"), sent)
        self.assertEqual([m["starts"] for m in out], [at("2027-02-25T13:00")])

    def test_a_class_with_its_own_time_zone(self):
        cls = [{**CLASSES[0], "timezone": "Europe/London"}]
        out = reminders.due(CFG, BATCH, ROWS, cls, [ANNA], self.DONE, at("2027-02-24T12:00"))
        self.assertEqual((out[0]["starts"], out[0]["timezone"]),
                         (at("2027-02-24T14:00"), "Europe/Oslo"))

    def test_two_hours_before_with_the_join_link(self):
        done = {(ANNA["member"], "d1"): 100}
        self.assertEqual(due(at("2027-02-24T10:59"), progress=done), [])
        out = due(at("2027-02-24T11:00"), progress=done)
        self.assertEqual(rules(out), [("live_class", "LC1 2027-02-24 13:00", ANNA["member"])])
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
                if reminders.due(cfg, BATCH, ROWS, cls, [ANNA], {}, r)]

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
        self.assertEqual(reminders.due(CFG, batch, ROWS, CLASSES, [ANNA], {},
                                       at("2027-01-28T09:00")), [])
        self.assertTrue(reminders.due(CFG, batch, ROWS, CLASSES, [ANNA], {},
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

    def test_not_started_counts_from_the_opening_of_the_pre_course(self):
        cfg = {**CFG, "precourse_start": "2027-01-27"}      # Anna enrolled a week earlier
        self.assertEqual(due(at("2027-01-27T10:00"), cfg=cfg), [])
        self.assertEqual(due(at("2027-02-02T19:00"), cfg=cfg), [])
        self.assertEqual(len(due(at("2027-02-03T09:00"), cfg=cfg)), 1)

    def test_a_student_who_has_started_gets_no_not_started_nudge(self):
        out = due(at("2027-01-28T10:00"), progress={(ANNA["member"], "d1"): 10})
        self.assertEqual(rules(out), [])

    def test_not_completed_five_days_before_day_1_to_those_not_done(self):
        out = due(at("2027-02-12T09:00"), students=[ANNA, BO],
                  progress={(ANNA["member"], "d1"): 100, (BO["member"], "d1"): 40})
        self.assertEqual([r for r in rules(out) if r[0] == "precourse_not_completed"],
                         [("precourse_not_completed", "precourse", BO["member"])])

    def test_nudged_until_a_live_class_without_chapters_begins(self):
        # It has no timetable row, and the batch's own start time (09:00) is not day 1's.
        def on(now):
            return [r[0] for r in rules(reminders.due({**CFG, "first_day": "2027-02-24"},
                    BATCH, [ROWS[0]], CLASSES, [ANNA], {}, at(now)))]
        self.assertEqual(on("2027-02-24T10:00"),
                         ["precourse_not_completed", "precourse_not_started"])
        self.assertEqual([r for r in on("2027-02-24T13:00")], [])

    def test_nothing_after_day_1_has_begun(self):
        out = due(at("2027-02-17T09:00"))
        self.assertEqual([r for r in rules(out) if r[0].startswith("precourse")], [])


class LaptopCheck(unittest.TestCase):
    """cominvent/solrtraining.com#207: get the laptop ready, days before day 1."""
    ON = {**CFG, "labs": 1, "laptop_check": 1, "laptop_check_days_before_day_1": 5}

    def laptop(self, now, cfg=None, students=(ANNA,), sent=frozenset()):
        return [m for m in due(at(now), students, cfg=cfg or self.ON, sent=sent)
                if m["rule"] == "laptop_check"]

    def test_five_days_before_day_1_to_everyone_once(self):
        self.assertEqual(self.laptop("2027-02-12T08:00"), [])
        out = self.laptop("2027-02-12T09:00")
        self.assertEqual([(m["occasion"], m["member"]) for m in out],
                         [("laptop", ANNA["member"])])
        self.assertEqual(out[0]["starts"], at("2027-02-17T09:00"))     # day 1, for the mail
        self.assertEqual(self.laptop("2027-02-13T10:00", sent={out[0]["key"]}), [])

    def test_not_for_a_training_without_labs_nor_with_the_rule_off(self):
        self.assertEqual(self.laptop("2027-02-12T09:00", {**self.ON, "labs": 0}), [])
        self.assertEqual(self.laptop("2027-02-12T09:00", {**self.ON, "laptop_check": 0}), [])
        self.assertEqual(self.laptop("2027-02-12T09:00", {**self.ON, "first_day": None}), [])

    def test_late_but_never_once_day_1_has_begun(self):
        self.assertEqual(len(self.laptop("2027-02-16T15:00")), 1)
        self.assertEqual(self.laptop("2027-02-17T09:00"), [])

    def test_a_student_enrolled_after_it_fell_due_has_it_in_the_enrolment_mail(self):
        self.assertEqual(self.laptop("2027-02-15T11:00", students=(BO,)), [])
        self.assertEqual(len(self.laptop("2027-02-15T11:00", students=(ANNA, BO))), 1)

    def test_without_a_pre_course(self):
        cfg = {**self.ON, "precourse_courses": []}
        self.assertEqual(len(self.laptop("2027-02-12T09:00", cfg)), 1)

    def test_the_box_is_whole_in_every_language(self):
        for lang in reminders.LANGUAGES:
            box = mails.laptop_box("https://lms/b?a=1&b=2", "Tuesday 16 February", lang)
            for t in ("table", "tr", "td", "ol", "p"):
                self.assertEqual(box.count(f"<{t}"), box.count(f"</{t}>"), t)
            self.assertIn('href="https://lms/b?a=1&amp;b=2"', box)
            self.assertNotRegex(box, "(?i)batch")
            # every style inline: a mail client drops the rest
            self.assertNotIn("<style", box)
            self.assertNotIn("Have this done by", mails.laptop_box("https://lms/b", "", lang))


class Shapes(unittest.TestCase):
    """Pre-course, classroom days and live classes are each optional."""

    def sent(self, rows, classes, **cfg):
        """Every mail of the whole delivery, run by the hour."""
        sent, out = set(), []
        now = at("2027-01-20T10:00")
        while now < at("2027-02-26T00:00"):
            for m in reminders.due({**CFG, **cfg}, BATCH, rows, classes, [ANNA], {}, now, sent):
                sent.add(m["key"])
                out.append((m["rule"], f"{now:%m-%d %H}"))
            now += dt.timedelta(hours=1)
        return out

    def test_all_three(self):
        self.assertEqual(self.sent(ROWS, CLASSES), [
            ("precourse_not_started", "01-27 10"), ("precourse_not_completed", "02-12 09"),
            ("classroom_day", "02-16 16"), ("classroom_day", "02-17 16"),
            ("live_class", "02-24 11")])

    def test_no_pre_course(self):
        self.assertEqual(self.sent(ROWS[1:], CLASSES, precourse_courses=[]), [
            ("classroom_day", "02-16 16"), ("classroom_day", "02-17 16"),
            ("live_class", "02-24 11")])

    def test_live_classes_only(self):
        self.assertEqual(self.sent([ROWS[0], ROWS[-1]], CLASSES, first_day="2027-02-24"), [
            ("precourse_not_started", "01-27 10"), ("precourse_not_completed", "02-19 09"),
            ("live_class", "02-24 11")])

    def test_live_classes_with_no_chapters_have_no_timetable(self):
        self.assertEqual(self.sent([], CLASSES, first_day="2027-02-24", precourse_courses=[]),
                         [("live_class", "02-24 11")])

    def test_classroom_only(self):
        self.assertEqual(self.sent(ROWS[:4], []), [
            ("precourse_not_started", "01-27 10"), ("precourse_not_completed", "02-12 09"),
            ("classroom_day", "02-16 16"), ("classroom_day", "02-17 16")])


class Rules(unittest.TestCase):
    def test_a_rule_that_is_off_sends_nothing(self):
        off = {**CFG, **{r: 0 for r in reminders.RULES}}
        for when in ("2027-01-27T10:00", "2027-02-12T09:00", "2027-02-16T16:00",
                     "2027-02-24T11:00"):
            self.assertEqual(due(at(when), cfg=off), [])

    def test_time_fields_in_every_spelling(self):
        for v in ("16:00", "16:00:00", dt.timedelta(hours=16), dt.time(16, 0)):
            self.assertEqual(reminders.as_time(v), dt.time(16, 0))


def doctype(name):
    d = json.loads((APP / f"doctype/{name}/{name}.json").read_text())
    return d, {f["fieldname"]: f for f in d["fields"]}


class Shipped(unittest.TestCase):
    """The doctypes and notifications this app installs on migrate."""

    def notifications(self):
        for path in sorted((APP / "notification").glob("*/*.json")):
            yield path, json.loads(path.read_text())

    def test_the_doctypes_are_whole(self):
        for name in ("delivery_reminders", "delivery_reminder_sent", "delivery_reminder_course"):
            d, fields = doctype(name)
            self.assertEqual(d["field_order"], [f["fieldname"] for f in d["fields"]])
            self.assertEqual(len(fields), len(d["fields"]))
        # rule:batch:member:occasion, each a name of up to 140 characters
        self.assertGreaterEqual(doctype("delivery_reminder_sent")[1]["key"]["length"], 24 + 3 * 141)

    def test_one_text_for_every_rule_in_every_language(self):
        """A language can be chosen only when all its texts are here."""
        languages = doctype("delivery_reminders")[1]["language"]["options"].split("\n")
        self.assertEqual(languages, list(reminders.LANGUAGES))
        self.assertEqual(doctype("delivery_reminder_sent")[1]["rule"]["options"].split("\n"),
                         list(reminders.RULES))
        for lang in languages:
            for rule in reminders.RULES:
                doc = SimpleNamespace(rule=rule, language=lang)
                hits = [n["name"] for _, n in self.notifications()
                        if eval(n["condition"], {"doc": doc})]
                self.assertEqual(len(hits), 1, (rule, lang, hits))

    def test_the_notifications(self):
        source = (APP / "doctype/delivery_reminder_sent/delivery_reminder_sent.py").read_text()
        known = set(doctype("delivery_reminder_sent")[1]) | set(re.findall(r"def (\w+)\(self", source))
        for path, n in self.notifications():
            self.assertEqual((n["document_type"], n["event"], n["is_standard"]),
                             ("Delivery Reminder Sent", "New", 1))
            # Frappe 16 checks `condition` only when condition_type says Python; left
            # out, every notification fired for every rule (seen on a local site).
            self.assertEqual(n["condition_type"], "Python")
            # Not Markdown: Frappe converts that before it runs Jinja, so two field
            # names with an underscore on one line become emphasis and the mail fails.
            self.assertEqual(n["message_type"], "HTML")
            self.assertEqual(n["recipients"], [{"receiver_by_document_field": "member"}])
            text = path.with_suffix(".html").read_text()
            self.assertEqual(text, n["message"])
            self.assertLessEqual(set(re.findall(r"doc\.(\w+)", n["subject"] + text)), known, path.name)

    def test_the_job_fills_only_fields_the_log_has(self):
        out = due(at("2027-02-24T11:00"), progress={(ANNA["member"], "d1"): 100})[0]
        self.assertLessEqual(set(out), set(doctype("delivery_reminder_sent")[1]))
        self.assertEqual(out["language"], "en")

    @unittest.skipUnless(MAIL_LIBS, "needs babel and jinja2, which Frappe has")
    def test_the_mails_as_frappe_renders_them(self):
        """The texts through Jinja, the dates through Babel."""
        from jinja2 import DebugUndefined
        from jinja2.sandbox import SandboxedEnvironment
        env = SandboxedEnvironment(undefined=DebugUndefined)
        starts = dt.datetime(2027, 2, 24, 13, 0)
        doc = {"member_name": "Anna <b>", "batch_title": "Search & Solr", "class_title": "Q & A",
               "timezone": "Europe/Oslo", "link": "https://lms/b", "join_url": "https://zoom/1",
               "instructor_name": "Kari", "instructor_email": "kari@example.com",
               "card_open": mails.card_open("Search & Solr", "https://lms", "/logo.png", "Brand"),
               "card_close": mails.CARD_CLOSE,
               "day_text": reminders.day_text(starts, "en"),
               "weekday_text": reminders.weekday_text(starts, "en"),
               "time_text": reminders.time_text(starts, "en"),
               "has_labs": True,
               "laptop_box": mails.laptop_box("https://lms/b", "Tuesday 23 February")}
        for path, n in self.notifications():
            html = env.from_string(path.with_suffix(".html").read_text()).render(doc=doc)
            subject = env.from_string(n["subject"]).render(doc=doc)
            for text in (html, subject):
                self.assertNotRegex(text, r"\{\{|\}\}|\{%|\*\*", path.name)
            self.assertIn("Anna &lt;b&gt;", html)
            # signed by the instructor, in the card, and in the students' words
            self.assertIn("<p>Kari, Solrtraining.com</p>", html)
            self.assertIn('<a href="mailto:kari@example.com">', html)
            self.assertTrue(html.startswith('<table class="body-table with-container"'))
            for t in ("table", "tr", "td"):
                self.assertEqual(html.count(f"<{t}"), html.count(f"</{t}>"), (path.name, t))
            self.assertNotRegex(html, "(?i)batch")
            alone = env.from_string(n["message"]).render(
                doc={**doc, "instructor_name": "", "instructor_email": ""})
            self.assertIn("<p>Solrtraining.com</p>", alone)
            self.assertNotIn("Questions?", alone)
            # a training's title is often just a customer and a place: say what it is
            self.assertRegex(html, r"Solr training for (<strong>)?Search &amp; Solr")
            self.assertIn('<a href="https://lms/b">', html)
            if "Live Class" in n["name"]:
                self.assertIn("starts on Wednesday 24 February at 13:00 (Europe/Oslo)", html)
                self.assertIn('<a href="https://zoom/1">', html)
                none = env.from_string(n["message"]).render(doc={**doc, "join_url": None})
                self.assertNotIn("Join the online session", none)
            talk = env.from_string(n["message"]).render(
                doc={**doc, "has_labs": False, "laptop_box": ""})
            self.assertNotIn("labctl", talk, path.name)     # no labs, no word of a laptop
            if "Classroom Day" in n["name"]:
                # one line, not the box: the evening before is too late to install Docker
                self.assertIn("Have you run <code>./labctl doctor</code>?", html)
                self.assertNotIn("laptop-box", html)
            if "Laptop Check" in n["name"]:
                self.assertIn('<table class="laptop-box"', html)
                self.assertIn("Have this done by <strong>Tuesday 23 February</strong>", html)
                self.assertEqual(subject, "Get your laptop ready for Search & Solr")

    def test_our_logo_stands_alone_in_the_card(self):
        ours = mails.card_open("T", "https://lms", "/files/solrtraining-mail-logo1a2b3c.png", "Brand")
        self.assertIn('alt="SolrTraining"', ours)
        self.assertNotIn("brand-name", ours)
        self.assertIn('<span class="brand-name">Brand</span>',
                      mails.card_open("T", "https://lms", "/files/other.png", "Brand"))

    @unittest.skipUnless(MAIL_LIBS, "needs babel and jinja2, which Frappe has")
    def test_our_logo_stands_alone_in_frappes_own_mails(self):
        """The wrapper, around the masthead of Frappe 16's templates/emails/standard.html."""
        from jinja2 import DebugUndefined, DictLoader
        from jinja2.sandbox import SandboxedEnvironment
        name = "templates/emails/standard.html"
        env = SandboxedEnvironment(undefined=DebugUndefined, loader=DictLoader({
            name: (ROOT / "solrtraining_material" / name).read_text(),
            "frappe/" + name: '{% if brand_logo %}<img src="{{ brand_logo }}" class="brand-logo"/>{% endif %}'
                              '{% if brand_name %}<b>{{ brand_name }}</b>{% endif %}{{ content }}'}))

        def mail(logo):
            return env.get_template(name).render(brand_logo=logo, brand_name="Brand",
                                                 content="<p>Hi</p>").strip()
        logo = f"/files/{mails.LOGO_FILE.name}"
        self.assertEqual(mail(logo), f'<img src="{logo}" class="brand-logo" alt="SolrTraining"/><p>Hi</p>')
        self.assertEqual(mail("/x.png"), '<img src="/x.png" class="brand-logo"/><b>Brand</b><p>Hi</p>')
        self.assertEqual(mail(None), "<b>Brand</b><p>Hi</p>")      # and a mail with no card

    def test_the_logo_goes_on_every_outgoing_account_and_is_uploaded_once(self):
        files, accounts = [], {"noreply": None, "sales": None}

        class File(SimpleNamespace):
            def insert(self, ignore_permissions=False):
                self.file_url = f"/files/{self.file_name}"
                files.append(self)
                return self
        frappe = SimpleNamespace(
            get_doc=lambda d: File(**d),
            get_all=lambda doctype, filters, pluck: list(accounts),
            db=SimpleNamespace(
                get_value=lambda doctype, filters, field: files[0].file_url if files else None,
                set_value=lambda doctype, name, field, value: accounts.update({name: value})))
        with mock.patch.dict(sys.modules, {"frappe": frappe}):
            mails.install_mail_logo()
            mails.install_mail_logo()
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].is_private, 0)
        self.assertEqual(set(accounts.values()), {"/files/solrtraining-mail-logo.png"})

    @unittest.skipUnless(MAIL_LIBS, "needs babel and jinja2, which Frappe has")
    def test_the_enrolment_mail(self):
        from jinja2 import DebugUndefined
        from jinja2.sandbox import SandboxedEnvironment
        env = SandboxedEnvironment(undefined=DebugUndefined)

        def mail(**facts):
            t = {"day_text": "Wednesday 17 February", "time_text": "09:00", "precourse": True,
                 "precourse_open": False, "precourse_start_text": "Wednesday 27 January",
                 "precourse_done_by_text": "Friday 12 February", "online": True,
                 "instructor": {"name": "Kari", "email": "kari@example.com"},
                 "laptop_box": "", **facts}
            # what the LMS passes, medium included, which the mail leaves out
            html = env.from_string(mails.ENROLMENT_FILE.read_text()).render(
                name="b", title="Search & Solr", student_name="Anna <b>", medium="Offline",
                training_facts=lambda name: t,
                frappe=SimpleNamespace(utils=SimpleNamespace(get_url=lambda p: "https://lms" + p)))
            self.assertNotRegex(html, r"\{\{|\}\}|\{%|Offline|Medium")
            return " ".join(re.sub(r"<[^>]+>", "", html).split()), html

        text, html = mail()
        self.assertEqual(text, (
            "Hi Anna &lt;b&gt;, You are enrolled in the Solr training for Search &amp; Solr. It starts on "
            "Wednesday 17 February at 09:00. There is some work to do on your own before then. "
            "You can start on Wednesday 27 January, and should be done by Friday 12 February. "
            "The training page has the full plan, all the material and the links to the online "
            "sessions: Open the training page Questions? Write to kari@example.com. "
            "Kari, Solrtraining.com"))
        self.assertIn('href="https://lms/lms/batches/b"', html)
        self.assertIn("You can start now, and", mail(precourse_open=True)[0])
        # A training with labs: the box, between the dates and the link to the page.
        box = mails.laptop_box("https://lms/lms/batches/b", "Tuesday 16 February")
        _, html = mail(laptop_box=box)
        text = " ".join(re.sub(r"<[^>]+>", " ", html).split()).replace(" ,", ",")
        self.assertIn("Friday 12 February. Important Before the training: get your laptop "
                      "ready The labs run on your own laptop", text)
        self.assertIn("Have this done by Tuesday 16 February : Install Docker Desktop. "
                      "Download the labs from the training page. Run ./labctl doctor, which "
                      "checks your laptop. Run ./labctl pull, which fetches what the labs "
                      "run. The full instructions are on the training page, with what to do "
                      "on Windows. The training page has the full plan", text)
        self.assertEqual(html.count("<table"), html.count("</table>"))
        # solrtraining.com's sync.py --verify looks for this in the template on the site
        self.assertIn("laptop_box", mails.ENROLMENT_FILE.read_text())
        plain, _ = mail(precourse=False, online=False, instructor={"name": "", "email": ""})
        self.assertNotIn("on your own", plain)
        self.assertTrue(plain.endswith("the full plan and all the material: "
                                       "Open the training page Solrtraining.com"), plain)


if __name__ == "__main__":
    unittest.main()
