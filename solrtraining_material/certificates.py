"""The certificate of training of a delivery (cominvent/solrtraining.com#293).

A student of a batch who passes the batch's exam gets an `LMS Certificate` for the
batch, the LMS's own kind: it shows on the student's profile, downloads as a PDF, and
the LMS mails the student when it is made. The LMS has no rule that ties a certificate
to a quiz (its button on the batch gives one to every student), so this module is that
rule and nothing more.

Which batches have one is in `Delivery Certificate`, one document per batch, written by
solrtraining.com's `sync.py --delivery` from the delivery file: the exam, the Print
Format, and what the certificate says the training was.

Who is due one is decided by `due()`, a plain function with no Frappe in it, so it is
tested offline (tests/test_certificates.py). `issue()` reads the LMS and inserts.
It is reached two ways, and either alone is enough:

- a new `LMS Quiz Submission` that passes such an exam queues `issue_for_exam`
  (`doc_events` in hooks.py), so the certificate comes within a minute;
- `run` goes through every batch each hour, for whatever the first way missed: a result
  changed by hand, a student enrolled after passing, a worker that was down.

A certificate is never issued in the student's own request. The LMS's mail is rendered
there and then, and its text is an Email Template, which a student may not read: the
insert would fail. The queued job and the hourly one run as Administrator.
"""
from __future__ import annotations

from pathlib import Path

DOCTYPE = "Delivery Certificate"
MAIL = "Training Certificate"           # the Email Template named in LMS Settings
MAIL_SUBJECT = "Your certificate of training: {{ batch_title or course_title }}"
MAIL_FILE = Path(__file__).parent / "certificate_mail.html"


def passed(row: dict, pass_mark: float = 0) -> bool:
    """A quiz submission that passes. It carries the pass mark it was held to; one
    that has none (0) is held to the quiz's own."""
    return (row.get("percentage") or 0) >= (row.get("passing_percentage") or pass_mark or 0)


def due(submissions: list[dict], enrolled, certified, pass_mark: float = 0) -> list[str]:
    """The members to issue a certificate to: each who has a passing submission, is
    enrolled in the batch and has no certificate for it yet. Once each, in the order
    they passed. A pass by somebody outside the batch (staff trying the exam) earns
    nothing."""
    enrolled, certified = set(enrolled), set(certified)
    out = []
    for row in submissions:
        member = row.get("member")
        if (member and member in enrolled and member not in certified and member not in out
                and passed(row, pass_mark)):
            out.append(member)
    return out


# ── Frappe ─────────────────────────────────────────────────────────────────

def on_submission(doc, method=None) -> None:
    """doc_events, LMS Quiz Submission on_update: runs in the student's own request, so
    it only looks whether this is a passed exam and queues the rest. Whatever goes wrong
    here must not cost the student their submission; the hourly job catches up."""
    import frappe

    try:
        if not doc.quiz or not frappe.db.exists(DOCTYPE, {"exam": doc.quiz, "enabled": 1}):
            return
        mark = frappe.db.get_value("LMS Quiz", doc.quiz, "passing_percentage")
        if passed({"percentage": doc.percentage,
                   "passing_percentage": doc.passing_percentage}, mark):
            frappe.enqueue("solrtraining_material.certificates.issue_for_exam", queue="short",
                           quiz=doc.quiz, enqueue_after_commit=True)
    except Exception:
        frappe.log_error(title=f"Certificate not queued for quiz submission {doc.name}")


def issue_for_exam(quiz: str) -> None:
    """The queued job. A job runs as the user who queued it, here the student."""
    import frappe

    frappe.set_user("Administrator")
    for name in frappe.get_all(DOCTYPE, {"exam": quiz, "enabled": 1}, pluck="name"):
        _issue_logged(name)


def run() -> None:
    """The scheduled job: every batch with an enabled Delivery Certificate."""
    import frappe

    for name in frappe.get_all(DOCTYPE, {"enabled": 1}, pluck="name"):
        _issue_logged(name)


def _issue_logged(name: str) -> None:
    import frappe

    try:
        issue(name)
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title=f"Certificates failed for {name}")


def issue(name: str) -> list[str]:
    """Issue the certificates that are due for one batch. Returns the members."""
    import frappe
    from frappe.utils import nowdate

    cfg = frappe.db.get_value(DOCTYPE, name, ["batch", "exam", "template", "enabled"],
                              as_dict=True)
    if not cfg or not cfg.enabled or not frappe.db.exists("LMS Batch", cfg.batch):
        return []
    submissions = frappe.get_all("LMS Quiz Submission", {"quiz": cfg.exam},
                                 ["member", "percentage", "passing_percentage"],
                                 order_by="creation asc")
    enrolled = frappe.get_all("LMS Batch Enrollment", {"batch": cfg.batch}, pluck="member")
    certified = frappe.get_all("LMS Certificate", {"batch_name": cfg.batch,
                                                    "course": ["is", "not set"]},
                               pluck="member")
    mark = frappe.db.get_value("LMS Quiz", cfg.exam, "passing_percentage")
    done = []
    for member in due(submissions, enrolled, certified, mark):
        try:
            frappe.get_doc({"doctype": "LMS Certificate", "member": member,
                            "batch_name": cfg.batch, "template": cfg.template,
                            "issue_date": nowdate(), "published": 1}
                           ).insert(ignore_permissions=True)
            frappe.db.commit()      # one at a time: a failure later must not undo this one
        except Exception:           # the other route got there first, or the mail failed
            frappe.db.rollback()
            frappe.log_error(title=f"Certificate not issued in {name}")
            continue
        done.append(member)
    return done


def install_certificate_mail() -> None:
    """after_install and after_migrate: the text of the mail the LMS sends with a new
    certificate, in place of its own "Congratulations on getting certified!" (a
    certificate of training certifies nobody). The text lives in this app, so an edit
    made on the site lasts until the next migrate. LMS Settings names one template for
    the whole site; it is set only while that field is empty or names ours."""
    import frappe

    doc = (frappe.get_doc("Email Template", MAIL) if frappe.db.exists("Email Template", MAIL)
           else frappe.new_doc("Email Template", name=MAIL))
    doc.update({"subject": MAIL_SUBJECT, "use_html": 1, "response_html": MAIL_FILE.read_text()})
    doc.save(ignore_permissions=True)
    if not frappe.db.get_single_value("LMS Settings", "certification_template"):
        frappe.db.set_single_value("LMS Settings", "certification_template", MAIL)
