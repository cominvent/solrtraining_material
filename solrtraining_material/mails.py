"""The parts the student mails share: the logo card, and what a delivery's mails say
about the training (its first day, its pre-course, its instructor).

The LMS puts its enrolment mail in a card with the site's logo by passing `header` to
`frappe.sendmail`. A Notification cannot pass one, so `card_open` and `card_close` give
the reminders the same card, with the class names of Frappe's own mail style sheet.
"""
from __future__ import annotations

import datetime as dt
from hashlib import md5
from html import escape
from pathlib import Path

ENROLMENT_MAIL = "Delivery Enrolment"       # the sync puts this name on each batch
ENROLMENT_SUBJECT = "Welcome to {{ title }}"
ENROLMENT_FILE = Path(__file__).parent / "enrolment_mail.html"
# The SolrTraining logo, sun and name, 28 px high at four times the size, on white: a
# mail program in dark mode would lose the dark letters on a transparent one. Drawn from
# slides/theme/assets/solrtraining-logo.svg in cominvent/solrtraining.com. PNG, because
# Gmail and Outlook show no SVG. templates/emails/standard.html knows it by this name.
LOGO_FILE = Path(__file__).parent / "solrtraining-mail-logo.png"


def card_open(title: str, site_url: str, logo: str | None, brand: str | None) -> str:
    """Everything before the text: the frame of Frappe's templates/emails/standard.html
    and its email_header.html, with the green dot the LMS uses."""
    masthead = ""
    if logo and LOGO_FILE.stem in logo:         # our logo spells the name itself
        brand = None
    if logo or brand:
        inner = (f'<img src="{escape(logo)}" height="28" class="brand-logo" alt="SolrTraining">'
                 if logo else "") \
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
    from frappe.utils import get_url, getdate, nowdate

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
            "online": bool(classes), "instructor": instructor(batch),
            # empty when the training has no labs, so the template needs no condition
            "laptop_box": laptop_box_for(batch, get_url(f"/lms/batches/{batch}"))}


# ── the laptop (cominvent/solrtraining.com#207) ────────────────────────────
#
# A training with labs needs a laptop with Docker, the labs and the images on it before
# the first day. The instructions are on the training page, written by solrtraining.com's
# sync, and nowhere else. The mails carry this box: what to do in one line each, by when,
# and the link. One box, the same in every mail that has it.

LAPTOP = {"en": {
    "kicker": "Important",
    "title": "Before the training: get your laptop ready",
    "why": "The labs run on your own laptop, in Docker. On a work laptop, installing "
           "Docker can need your IT department, so start early.",
    "by": "Have this done by <strong>{day}</strong>:",
    "steps": ("Install Docker Desktop.",
              "Download the labs from the training page.",
              "Run <code>./labctl doctor</code>, which checks your laptop.",
              "Run <code>./labctl pull</code>, which fetches what the labs run."),
    "more": "The full instructions are on the training page",
    "windows": ", with what to do on Windows.",
}}
SKY, NAVY = "#1597d4", "#082b50"


def laptop_box(link: str, done_by: str, language: str = "en") -> str:
    """The framed box, as HTML with its styles inline: a mail client keeps little else.
    `done_by` is a day already written out, or empty."""
    t = LAPTOP[language]
    steps = "".join(f'<li style="margin:0 0 4px">{step}</li>' for step in t["steps"])
    by = f'<p style="margin:0 0 6px">{t["by"].format(day=escape(done_by))}</p>' if done_by else ""
    return (f'<table class="laptop-box" width="100%" cellpadding="0" cellspacing="0" '
            f'style="margin:18px 0;border:2px solid {SKY};border-radius:8px;background:#f2f9fd">'
            f'<tr><td style="padding:14px 18px;font-size:14px;line-height:1.5">'
            f'<p style="margin:0 0 4px;font-size:11px;font-weight:bold;letter-spacing:.1em;'
            f'text-transform:uppercase;color:{SKY}">{t["kicker"]}</p>'
            f'<p style="margin:0 0 8px;font-size:16px;font-weight:bold;color:{NAVY}">{t["title"]}</p>'
            f'<p style="margin:0 0 8px">{t["why"]}</p>{by}'
            f'<ol style="margin:0 0 10px;padding-left:22px">{steps}</ol>'
            f'<p style="margin:0"><a href="{escape(link)}">{t["more"]}</a>{t["windows"]}</p>'
            f'</td></tr></table>')


def laptop_facts(batch: str) -> dict:
    """Whether the batch's training has labs to run on a laptop, and the last day to
    have the laptop ready by: the day before the first day of class. Both from the
    Delivery Reminders the sync writes; a batch without one has no labs to prepare for."""
    import frappe

    from solrtraining_material import reminders as r

    cfg = frappe.db.get_value("Delivery Reminders", batch, ["labs", "first_day", "language"],
                              as_dict=True) or frappe._dict()
    first = r.as_date(cfg.first_day)
    lang = cfg.language or "en"
    by = first - dt.timedelta(days=1) if first else None
    return {"labs": bool(cfg.labs), "language": lang,
            "done_by_text": r.day_text(dt.datetime.combine(by, dt.time()), lang) if by else ""}


def laptop_box_for(batch: str, link: str) -> str:
    """The box for a batch's mail, or nothing when its training has no labs."""
    f = laptop_facts(batch)
    return laptop_box(link, f["done_by_text"], f["language"]) if f["labs"] else ""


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


def install_mail_logo() -> None:
    """after_install and after_migrate: put our logo on every outgoing Email Account, where
    Frappe looks before it takes the site's own logo. So all mail has it, and the login
    page and the LMS's menu keep theirs. An edit made on the site lasts until the next
    migrate. Written without saving the account, because a save logs in to the mail server."""
    import frappe

    content = LOGO_FILE.read_bytes()
    # Frappe adds a suffix to a name already taken, so an unchanged logo is found by content
    url = frappe.db.get_value("File", {"content_hash": md5(content, usedforsecurity=False).hexdigest(),
                                       "file_name": ["like", f"{LOGO_FILE.stem}%"],
                                       "is_private": 0}, "file_url")
    if not url:
        doc = frappe.get_doc({"doctype": "File", "file_name": LOGO_FILE.name, "is_private": 0,
                              "folder": "Home/Attachments", "content": content})
        url = doc.insert(ignore_permissions=True).file_url
    for name in frappe.get_all("Email Account", {"enable_outgoing": 1}, pluck="name"):
        frappe.db.set_value("Email Account", name, "brand_logo", url)
