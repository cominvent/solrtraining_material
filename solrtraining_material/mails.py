"""The parts the student mails share: the logo card, and what a delivery's mails say
about the training (its first day, its pre-course, its instructor).

The LMS puts its enrolment mail in a card with the site's logo by passing `header` to
`frappe.sendmail`. A Notification cannot pass one, so `card_open` and `card_close` give
the reminders the same card, with the class names of Frappe's own mail style sheet.
"""
from __future__ import annotations

import datetime as dt
from html import escape
from pathlib import Path

ENROLMENT_MAIL = "Delivery Enrolment"       # the sync puts this name on each batch
ENROLMENT_SUBJECT = "Welcome to {{ title }}"
ENROLMENT_FILE = Path(__file__).parent / "enrolment_mail.html"


def card_open(title: str, site_url: str, logo: str | None, brand: str | None) -> str:
    """Everything before the text: the frame of Frappe's templates/emails/standard.html
    and its email_header.html, with the green dot the LMS uses."""
    masthead = ""
    if logo or brand:
        inner = (f'<img src="{escape(logo)}" height="28" class="brand-logo">' if logo else "") \
            + (f'<span class="brand-name">{escape(brand)}</span>' if brand else "")
        masthead = ('<tr><td align="left" valign="middle" class="email-masthead">'
                    f'<a href="{escape(site_url)}" style="text-decoration:none !important">{inner}</a></td></tr>')
    return ('<table class="body-table with-container" cellpadding="0" cellspacing="0"><tr>'
            '<td class="body-content" align="center" valign="top">'
            '<table class="email-container" border="0" cellpadding="0" cellspacing="0" width="600">'
            f'{masthead}<tr><td valign="top" class="email-title-cell">'
            '<table class="email-header" border="0" cellpadding="0" cellspacing="0" width="100%">'
            '<tr><td><h1 class="email-header-title">'
            '<span class="indicator indicator-green"></span> '
            f'<span>{escape(title)}</span></h1></td></tr></table></td></tr>'
            '<tr><td valign="top" class="email-body-cell"><table class="email-body" border="0" '
            'cellpadding="0" cellspacing="0" width="100%"><tr><td valign="top">')


CARD_CLOSE = "</td></tr></table></td></tr></table></td></tr></table>"


def site_card(title: str) -> str:
    from frappe.email.email_body import get_brand_logo, get_brand_name
    from frappe.email.doctype.email_account.email_account import EmailAccount
    from frappe.utils import get_url

    return card_open(title, get_url(), get_brand_logo(EmailAccount.find_outgoing()),
                     get_brand_name())


def instructor(batch: str) -> dict:
    """The batch's first instructor: `name` and `email`, empty when it has none."""
    import frappe

    users = frappe.get_all("Course Instructor", {"parent": batch, "parenttype": "LMS Batch"},
                           pluck="instructor", order_by="idx", limit=1)
    row = users and frappe.db.get_value("User", users[0], ["full_name", "email"], as_dict=True)
    return {"name": row.full_name, "email": row.email} if row else {"name": "", "email": ""}


def training_facts(batch: str) -> dict:
    """For the enrolment mail's template (a Jinja method, see hooks.py), which the LMS
    gives only the batch's own dates. Those begin with the pre-course, so the first day
    of class comes from the Delivery Reminders the sync writes."""
    import frappe
    from frappe.utils import getdate, nowdate

    from solrtraining_material import reminders as r

    b = frappe.db.get_value("LMS Batch", batch, ["start_date", "start_time"], as_dict=True)
    cfg = frappe.db.get_value("Delivery Reminders", batch,
                              ["first_day", "language", "precourse_start", "precourse_done_by"],
                              as_dict=True) or frappe._dict()
    lang = cfg.language or "en"
    first = r.as_date(cfg.first_day) or r.as_date(b.start_date)
    classes = frappe.get_all("LMS Live Class", {"batch_name": batch}, ["date", "time"])
    rows = frappe.get_all("LMS Batch Timetable", {"parent": batch, "parenttype": "LMS Batch"},
                          ["date", "start_time"])
    times = [r.as_time(t) for d, t in [(x.date, x.start_time) for x in rows]
             + [(x.date, x.time) for x in classes] if r.as_date(d) == first and t is not None]
    starts = dt.datetime.combine(first, min(times, default=r.as_time(b.start_time, r.DAY_START)))

    def text(day):
        return r.day_text(dt.datetime.combine(r.as_date(day), dt.time()), lang) if day else ""

    opens = cfg.precourse_start
    return {"day_text": r.day_text(starts, lang), "time_text": r.time_text(starts, lang),
            "precourse": bool(opens),
            "precourse_open": bool(opens) and getdate(opens) <= getdate(nowdate()),
            "precourse_start_text": text(opens),
            "precourse_done_by_text": text(cfg.precourse_done_by),
            "online": bool(classes), "instructor": instructor(batch)}


def install_enrolment_mail() -> None:
    """after_install and after_migrate: the Email Template the sync puts on a delivery's
    batch, in place of the LMS's own enrolment mail. The text lives in this app, so an
    edit made on the site lasts until the next migrate."""
    import frappe

    doc = (frappe.get_doc("Email Template", ENROLMENT_MAIL)
           if frappe.db.exists("Email Template", ENROLMENT_MAIL)
           else frappe.new_doc("Email Template", name=ENROLMENT_MAIL))
    doc.update({"subject": ENROLMENT_SUBJECT, "use_html": 1,
                "response_html": ENROLMENT_FILE.read_text()})
    doc.save(ignore_permissions=True)
