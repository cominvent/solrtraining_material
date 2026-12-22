"""Mail a training's instructors when somebody writes in its discussion
(cominvent/solrtraining-frappe#12).

The LMS tells the batch's instructors and students about a post with an in-app
notification of type Alert, and Frappe never mails that type. So nobody hears about a
question unless they are logged in. This mails the instructors, and only them.

`mail_instructors` runs after every new Discussion Reply (`doc_events` in hooks.py), in
the student's own request: whatever goes wrong here must not lose the post.
"""
from __future__ import annotations

from pathlib import Path

MAIL_FILE = Path(__file__).parent / "discussion_mail.html"


def mail_instructors(doc, method=None) -> None:
    import frappe

    try:
        _mail_instructors(doc)
    except Exception:
        frappe.log_error(title=f"No mail to the instructors about discussion post {doc.name}")


def _mail_instructors(doc) -> None:
    import frappe
    from frappe.utils import escape_html, get_url
    from lms.lms.utils import get_lms_route

    topic = frappe.db.get_value("Discussion Topic", doc.topic,
                                ["reference_doctype", "reference_docname"], as_dict=True)
    if not topic or topic.reference_doctype != "LMS Batch":
        return
    to = recipients(doc, topic)
    if not to:
        return

    batch = topic.reference_docname
    title = frappe.db.get_value("LMS Batch", batch, "title")
    author = frappe.db.get_value("User", doc.owner, ["full_name", "email"], as_dict=True)
    name = author.full_name or doc.owner
    subject = f"{name} wrote in the discussion of {title}"
    message = frappe.render_template(MAIL_FILE.read_text(), {
        "author": name, "content": doc.reply,
        "link": get_url(get_lms_route(f"batches/{batch}#discussions"))})
    for email in to:        # one mail each, so that nobody sees the others' addresses
        frappe.sendmail(recipients=email, subject=subject, message=message,
                        reply_to=author.email, header=[escape_html(subject), "green"], retry=3)


def recipients(doc, topic) -> list[str]:
    """The addresses of the batch's instructors, without the one who wrote the post, anyone
    who has turned mail off in their Notification Settings, and anyone the post mentions
    and Frappe therefore mails already."""
    import frappe
    from frappe.desk.doctype.notification_settings.notification_settings import (
        is_email_notifications_enabled,
        is_email_notifications_enabled_for_type,
    )
    from lms.lms.utils import get_mention_recipients

    instructors = frappe.get_all(
        "Course Instructor", {"parent": topic.reference_docname, "parenttype": "LMS Batch"},
        pluck="instructor", order_by="idx")
    mentioned = get_mention_recipients(doc, topic)
    out = []
    for user in dict.fromkeys(instructors):
        if user == doc.owner or not is_email_notifications_enabled(user):
            continue
        if user in mentioned and is_email_notifications_enabled_for_type(user, "Mention"):
            continue
        email = frappe.db.get_value("User", {"name": user, "enabled": 1}, "email")
        if email:
            out.append(email)
    return out
