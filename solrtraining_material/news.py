"""The student's own choice: "tell me by e-mail when new or updated courses are released"
(cominvent/solrtraining.com#343).

Marketing mail to a person needs that person's consent, so nobody is told about a new
course unless they have said yes here. The answer is off until the student turns it on,
and is asked for in three places:

  the sign-up form     an unticked box (templates/includes/course_news_signup.html)
  /course-news         a page that shows the answer and changes it, for a signed-in
                       student and for anybody who follows the link from a mail
  the certificate mail a link to that page, for a student who has not said yes

It is kept on the User: `st_course_news` (the answer), and when and where it was last
given (`st_course_news_at`, `st_course_news_from`), because consent has to be shown.

This module sends nothing. Whoever mails about a release asks `subscribers()`, and puts
`course_news_link(user)` in the mail as its way out.

`key()` and `valid()` are free of Frappe.
"""
from __future__ import annotations

import hashlib
import hmac
from urllib.parse import quote

import frappe

FIELD = "st_course_news"
FIELD_AT = "st_course_news_at"
FIELD_FROM = "st_course_news_from"
PAGE = "/course-news"
SIGNUP_ARG = "course_news"                # what the sign-up form sends with a ticked box
# where an answer came from, as written to FIELD_FROM
SIGNUP, OWN_PAGE, MAIL_LINK = "sign-up form", "course-news page", "link in a mail"

LMS_SIGN_UP = "lms.lms.user.sign_up"
FRAPPE_SIGN_UP = "frappe.core.doctype.user.user.sign_up"
LMS_FORM = "lms/templates/signup-form.html"


def key(user: str, secret: str) -> str:
    """What a link in a mail carries beside the address, so that only the person who got
    the mail can change the answer. Made from the site's own secret, and good for this
    one purpose only."""
    text = f"course-news:{(user or '').strip().lower()}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), text, hashlib.sha256).hexdigest()[:32]


def valid(user: str, given: str, secret: str) -> bool:
    return bool(user and given and secret) and hmac.compare_digest(key(user, secret), str(given))


# ── Frappe ────────────────────────────────────────────────────────────────────────
def _secret() -> str:
    from frappe.utils.password import get_encryption_key
    return get_encryption_key()


def install_fields() -> None:
    """after_install and after_migrate: the three fields on User, off by default."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({"User": [
        {"fieldname": "st_course_news_section", "fieldtype": "Section Break",
         "label": "News about courses", "insert_after": "bio", "collapsible": 1},
        {"fieldname": FIELD, "fieldtype": "Check", "default": "0",
         "label": "Tell me about new and updated courses",
         "description": "The student's own choice. Change it for somebody only when they ask.",
         "insert_after": "st_course_news_section"},
        {"fieldname": FIELD_AT, "fieldtype": "Datetime", "label": "Answered", "read_only": 1,
         "insert_after": FIELD},
        {"fieldname": FIELD_FROM, "fieldtype": "Data", "label": "Answered on", "read_only": 1,
         "insert_after": FIELD_AT},
    ]}, ignore_validate=True)


def course_news_link(user: str) -> str:
    """The address of the page for one person, for a mail: it works without logging in.
    Also a Jinja method (hooks.py), which is why its name says what it is about. It never
    costs the mail it is in: when the key cannot be made, the link is to the page alone,
    which asks the student to log in."""
    from frappe.utils import get_url
    try:
        return get_url(f"{PAGE}?user={quote(user, safe='')}&key={key(user, _secret())}")
    except Exception:
        frappe.log_error(title="course news: no link for a mail")
        return get_url(PAGE)


def course_news_wanted(user: str) -> bool:
    """Also a Jinja method (hooks.py). Never costs the mail either: when the answer
    cannot be read it says yes, so that the mail asks nothing."""
    try:
        return bool(frappe.db.get_value("User", user, FIELD))
    except Exception:
        frappe.log_error(title="course news: answer not read for a mail")
        return True


def subscribers() -> list[str]:
    """Everybody who may be mailed about a release: said yes, has logged in at least once
    (a box ticked on the sign-up form for an address that never logged in is no
    consent: anybody can type an address there), and the account is enabled."""
    return frappe.get_all("User", {FIELD: 1, "enabled": 1, "last_login": ["is", "set"]},
                          pluck="name", order_by="name")


def answer(user: str, on: bool, source: str) -> None:
    from frappe.utils import now_datetime

    frappe.db.set_value("User", user, {FIELD: 1 if on else 0, FIELD_AT: now_datetime(),
                                       FIELD_FROM: source}, update_modified=False)


def who(user: str | None = None, given: str | None = None) -> tuple[str | None, str]:
    """(account, source) for a visit to the page or a change made from it: the address
    of a valid link if there is one, otherwise whoever is signed in, otherwise nobody."""
    if user and given:
        name = valid(user, given, _secret()) and frappe.db.get_value(
            "User", {"name": user.strip().lower(), "enabled": 1}, "name")
        return (name or None), MAIL_LINK
    me = frappe.session.user
    return (None if me in (None, "", "Guest") else me), OWN_PAGE


def _choose(on, user: str | None = None, key: str | None = None) -> dict:
    """The page's button. A guest may call it, and gets through only with a valid link.
    POST only: a mail scanner that opens every link in a mail must not answer for the
    student."""
    account, source = who(user, key)
    if not account:
        frappe.throw("This link is not valid any more. Log in to change your choice.",
                     frappe.PermissionError)
    on = str(on).strip().lower() in ("1", "true", "yes", "on")
    answer(account, on, source)
    return {"on": on}


def _signed_up(original: str, kwargs: dict):
    """The sign-up, as the LMS or Frappe does it, and then the box. The reply is theirs,
    untouched: it must not tell a guest whether an address has an account. An address
    that had an account before keeps its answer. Nothing here may cost the sign-up."""
    wanted = str(kwargs.pop(SIGNUP_ARG, "") or "").strip().lower() in ("1", "true", "yes", "on")
    email = (kwargs.get("email") or "").strip()
    before = None
    if wanted and email:
        try:
            before = frappe.db.get_value("User", {"email": email}, "name")
        except Exception:
            wanted = False
            frappe.log_error(title="course news: sign-up lookup failed")
    reply = frappe.call(original, **kwargs)
    if wanted and email and not before:
        try:
            created = frappe.db.get_value("User", {"email": email}, "name")
            if created:
                answer(created, True, SIGNUP)
        except Exception:
            frappe.log_error(title="course news: answer from sign-up not saved")
    return reply


def signup_template() -> str:
    """hooks.py, `signup_form_template`: the form the LMS would show, with our box added.
    Frappe takes the last app's answer, and this app is installed after the LMS."""
    try:
        base = frappe.get_attr("lms.plugins.show_custom_signup")()
    except Exception:
        base = "frappe/templates/signup.html"
    return ("solrtraining_material/templates/signup_lms.html" if base == LMS_FORM
            else "solrtraining_material/templates/signup_frappe.html")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def choose(on=None, user: str | None = None, key: str | None = None):
    return _choose(on, user, key)


# Stand in for the two sign-ups through `override_whitelisted_methods` (hooks.py).
@frappe.whitelist(allow_guest=True, methods=["POST"])
def lms_sign_up(**kwargs):
    return _signed_up(LMS_SIGN_UP, kwargs)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def frappe_sign_up(**kwargs):
    return _signed_up(FRAPPE_SIGN_UP, kwargs)
