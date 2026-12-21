"""Reminders and pre-course nudges for a delivery (cominvent/solrtraining-frappe#24).

Every hour `run` looks at each batch that has a `Delivery Reminders` document,
works out which mails are due, and inserts one `Delivery Reminder Sent` per student and
occasion. Inserting it is what sends the mail: a standard Notification of this app
fires on New, with the rule's own text. The document's `key` is unique, so nothing is
ever sent twice, however often the job runs.

What is due is decided by `due()`, a plain function with no Frappe in it, so it is
tested offline (tests/test_reminders.py). Dates and people come from the LMS: the
batch timetable, its live classes, its enrolments and course progress. The rules and
their offsets come from `Delivery Reminders`, which solrtraining.com's `sync.py
--delivery` writes from the delivery file.

A mail is only sent inside its window: from the moment it is due until the occasion
starts. A reminder whose occasion has begun, because the job was down or the batch was
made late, is dropped rather than sent late.

Mails go out in the daytime only, on the batch's clock (see `daytime`).
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

RULES = ("classroom_day", "live_class", "precourse_not_started", "precourse_not_completed")
NUDGE_AT = dt.time(9, 0)        # the not-completed nudge has a day, not a time
DAY_START = dt.time(9, 0)       # when a classroom day starts, if the batch has no time

# Mails go out from 08:00 until 20:00 in the batch's time zone. The job is hourly, so
# what is due after 19:00 has no run left that day.
SEND_FROM, SEND_LAST, SEND_UNTIL = dt.time(8, 0), dt.time(19, 0), dt.time(20, 0)


def daytime(when: dt.datetime, starts: dt.datetime) -> dt.datetime:
    """When to send a mail that falls due at `when`, for something at `starts`.

    One that falls due outside daytime waits for the morning. If the morning leaves less
    than an hour before the start (an early or a late class), it goes the evening before
    it was due instead, so that it is never lost."""
    if SEND_FROM <= when.time() <= SEND_LAST:
        return when
    late = when.time() > SEND_LAST
    day = dt.timedelta(days=1)
    morning = dt.datetime.combine(when.date() + day * late, SEND_FROM, tzinfo=when.tzinfo)
    if morning + dt.timedelta(hours=1) <= starts:
        return morning
    return dt.datetime.combine(when.date() - day * (not late), SEND_LAST, tzinfo=when.tzinfo)


def as_time(v, default: dt.time | None = None) -> dt.time | None:
    """A Time field as Frappe gives it: a timedelta from the database, a string, or None."""
    if v is None or v == "":
        return default
    if isinstance(v, dt.time):
        return v
    if isinstance(v, dt.timedelta):
        secs = int(v.total_seconds())
        return dt.time(secs // 3600 % 24, secs // 60 % 60)
    h, m, *_ = str(v).split(":")
    return dt.time(int(h), int(m))


def as_date(v) -> dt.date | None:
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return dt.date.fromisoformat(str(v)[:10])


def due(cfg: dict, batch: dict, days: list, classes: list[dict], students: list[dict],
        progress: dict, now: dt.datetime, sent: set[str] = frozenset()) -> list[dict]:
    """The mails to send now, one dict per student and occasion.

    cfg       the Delivery Reminders fields, `precourse_courses` as a list of course names
    batch     name, title, timezone, start_time
    days      the dates of the batch timetable
    classes   the batch's live classes: name, title, date, time, join_url
    students  member, member_name, enrolled (an aware datetime)
    progress  (member, course) -> progress in per cent, from LMS Enrollment
    now       an aware datetime
    sent      keys already sent
    """
    tz = ZoneInfo(batch.get("timezone") or "Europe/Oslo")
    now = now.astimezone(tz)
    if not SEND_FROM <= now.time() < SEND_UNTIL:
        return []

    def at(day: dt.date, t: dt.time) -> dt.datetime:
        return dt.datetime.combine(day, t, tzinfo=tz)

    live_dates = {as_date(c["date"]) for c in classes}
    dated = sorted({as_date(d) for d in days if d})
    first_day = as_date(cfg.get("first_day")) or (min(dated + sorted(live_dates))
                                                    if dated or live_dates else None)
    starts_day = as_time(batch.get("start_time"), DAY_START)
    out = []

    def add(rule, student, occasion, title, starts, join_url=None):
        key = f"{rule}:{batch['name']}:{student['member']}:{occasion}"
        if key in sent:
            return
        out.append({"key": key, "rule": rule, "member": student["member"],
                    "member_name": student.get("member_name") or student["member"],
                    "occasion": occasion, "occasion_title": title,
                    "starts": starts, "join_url": join_url,
                    # in words, for the mail: Jinja in a Notification has no date format
                    "when_text": f"{starts:%A} {starts.day} {starts:%B} at {starts:%H:%M}",
                    "day_text": f"{starts:%A} {starts.day} {starts:%B}",
                    "weekday_text": f"{starts:%A}"})

    if cfg.get("classroom_day") and first_day:
        # The pre-course row sits before the first day; a day with a live class is
        # reminded by the live-class rule.
        for day in (d for d in dated if d >= first_day and d not in live_dates):
            begins = at(day, starts_day)
            when = at(day - dt.timedelta(days=int(cfg.get("classroom_day_days_before") or 0)),
                      as_time(cfg.get("classroom_day_at"), dt.time(16, 0)))
            if daytime(when, begins) <= now < begins:
                for s in students:
                    add("classroom_day", s, day.isoformat(),
                        f"{batch.get('title') or batch['name']}, {day:%A} {day.day} {day:%B}",
                        begins)

    if cfg.get("live_class"):
        for c in classes:
            begins = at(as_date(c["date"]), as_time(c["time"]))
            when = begins - dt.timedelta(hours=int(cfg.get("live_class_hours_before") or 0))
            if daytime(when, begins) <= now < begins:
                for s in students:
                    add("live_class", s, c["name"], c.get("title") or "Live class", begins,
                        c.get("join_url"))

    courses = list(cfg.get("precourse_courses") or [])
    if courses and first_day:
        day1 = at(first_day, starts_day)

        def pct(s, c):
            return float(progress.get((s["member"], c)) or 0)

        if cfg.get("precourse_not_started"):
            n = int(cfg.get("precourse_not_started_days_after_enrolment") or 0)
            for s in students:
                enrolled = s["enrolled"].astimezone(tz)
                when = enrolled + dt.timedelta(days=n)
                if when >= day1:            # too close to day 1 to wait: at once
                    when = enrolled
                if daytime(when, day1) <= now < day1 and all(pct(s, c) <= 0 for c in courses):
                    add("precourse_not_started", s, "precourse", "Before the course", day1)

        if cfg.get("precourse_not_completed"):
            n = int(cfg.get("precourse_not_completed_days_before_day_1") or 0)
            when = at(first_day - dt.timedelta(days=n), NUDGE_AT)
            if daytime(when, day1) <= now < day1:
                for s in students:
                    if not all(pct(s, c) >= 100 for c in courses):
                        add("precourse_not_completed", s, "precourse", "Before the course",
                            day1)
    return out


# ── Frappe ─────────────────────────────────────────────────────────────────

def run() -> None:
    """The scheduled job: every batch with a Delivery Reminders document."""
    import frappe

    for name in frappe.get_all("Delivery Reminders", pluck="name"):
        try:
            send_for(name)
        except Exception:
            frappe.db.rollback()
            frappe.log_error(title=f"Delivery reminders failed for {name}")


def send_for(name: str, now: dt.datetime | None = None) -> list[str]:
    """Send what is due for one batch. Returns the keys sent."""
    import frappe
    from frappe.utils import get_system_timezone, get_url

    cfg = frappe.get_doc("Delivery Reminders", name)
    batch = frappe.db.get_value("LMS Batch", cfg.batch,
                                ["name", "title", "timezone", "start_time"], as_dict=True)
    if not batch:
        return []
    days = frappe.get_all("LMS Batch Timetable",
                          {"parent": batch.name, "parenttype": "LMS Batch"}, pluck="date")
    classes = frappe.get_all("LMS Live Class", {"batch_name": batch.name},
                             ["name", "title", "date", "time", "join_url"])
    system_tz = ZoneInfo(get_system_timezone())
    students = [{"member": e.member, "member_name": e.member_name,
                 "enrolled": e.creation.replace(tzinfo=system_tz)}
                for e in frappe.get_all("LMS Batch Enrollment", {"batch": batch.name},
                                        ["member", "member_name", "creation"])]
    courses = [r.course for r in cfg.precourse_courses]
    progress = {}
    if courses and students:
        for e in frappe.get_all("LMS Enrollment",
                                {"course": ["in", courses],
                                 "member": ["in", [s["member"] for s in students]]},
                                ["member", "course", "progress"]):
            progress[(e.member, e.course)] = e.progress
    sent = set(frappe.get_all("Delivery Reminder Sent", {"batch": batch.name}, pluck="key"))
    values = cfg.as_dict()
    values["precourse_courses"] = courses
    now = now or dt.datetime.now(dt.timezone.utc)
    done = []
    for m in due(values, batch, days, classes, students, progress, now, sent):
        frappe.get_doc({
            "doctype": "Delivery Reminder Sent", **m,
            "batch": batch.name, "batch_title": batch.title,
            # stored as the batch's wall-clock time, which is what the mail shows
            "starts": m["starts"].replace(tzinfo=None),
            "link": get_url(f"/lms/batches/{batch.name}"),
        }).insert(ignore_permissions=True)
        frappe.db.commit()      # one at a time: a failure later must not unsend this
        done.append(m["key"])
    return done


# The LMS's own daily reminders, which ours replace: a student never gets both
# (Jan's rule 5 on cominvent/solrtraining-frappe#24).
LMS_REMINDER_JOBS = (
    "lms.lms.doctype.lms_batch.lms_batch.send_batch_start_reminder",
    "lms.lms.doctype.lms_live_class.lms_live_class.send_live_class_reminder",
)


def stop_lms_reminders() -> None:
    """after_migrate: stop the LMS's built-in reminder jobs. A migrate syncs the job
    types from the hooks again, so this runs after every one."""
    import frappe

    for method in LMS_REMINDER_JOBS:
        for name in frappe.get_all("Scheduled Job Type", {"method": method}, pluck="name"):
            frappe.db.set_value("Scheduled Job Type", name, "stopped", 1)
