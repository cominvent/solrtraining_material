"""Hide a lab's download button from a student who has the lab in their batch's zip.

A lab lesson has the button "Download the lab bundle (zip)", the zip of that one chapter.
A batch has its own zip with all its labs, linked from the training page, so its students
should not download the same lab again (cominvent/solrtraining.com#337).

The lesson is one text for everybody, so the button is taken out of the answer to the
browser: `get_lesson` below stands in for the LMS's own (`override_whitelisted_methods` in
hooks.py). Nothing is stored, and the zip itself is still served to whoever may have it.

Which labs a batch's zip holds is in its entry in the material.json of its Solr version:
    "labs-<delivery>": {"delivery": "<slug>", "chapters": ["<chapter-slug>", …]}
A lab that is not on that list keeps its button, because the student has no other way to
get it. So does every lab while the entry has no list.
"""
from __future__ import annotations

import json
import re

import frappe

from solrtraining_material.renderer import in_delivery, load_manifest

# The link to a chapter's own lab zip, as solrtraining.com's sync writes it: under the
# folder of its Solr version, /material/solr10/<chapter>/lab-<chapter>.zip, or without
# one in a lesson synced before the versions had folders.
LAB_ZIP_LINK = re.compile(
    r"""<a\b[^>]*\bhref=["'](?:https?://[^/"']+)?/material/(?:(solr\d+)/)?([^/"']+)/lab-\2\.zip["'][^>]*>.*?</a>""",
    re.S | re.I)


def in_a_batch_zip(chapter: str, version: str = "") -> bool:
    """The current user is a student of a batch whose zip holds this chapter's lab. The
    zip is looked for in the manifest of the lab's own Solr version."""
    return any(chapter in (entry.get("chapters") or []) and in_delivery(entry["delivery"])
               for entry in load_manifest(version).values() if entry.get("delivery"))


def without_lab_buttons(html: str) -> str:
    return LAB_ZIP_LINK.sub(lambda m: "" if in_a_batch_zip(m.group(2), m.group(1) or "") else m.group(0), html)


def without_buttons_in_blocks(content: str) -> str:
    """The same for a lesson's `content`, which is EditorJS JSON. A paragraph that held
    nothing but the button goes with it."""
    doc = json.loads(content)
    blocks, changed = [], False
    for block in doc.get("blocks") or []:
        data = block.get("data")
        text = data.get("text") if isinstance(data, dict) else None
        if isinstance(text, str) and (new := without_lab_buttons(text)) != text:
            changed = True
            if not new.strip():
                continue
            data["text"] = new
        blocks.append(block)
    if not changed:
        return content
    doc["blocks"] = blocks
    return json.dumps(doc)


@frappe.whitelist(allow_guest=True)
def get_lesson(**kwargs):
    # frappe.call passes only the arguments the LMS method takes. The LMS's own checks
    # and rate limit run as before.
    lesson = frappe.call("lms.lms.utils.get_lesson", **kwargs)
    if not lesson or frappe.session.user == "Guest":
        return lesson
    try:
        hidden = {}
        if lesson.get("content"):
            hidden["content"] = without_buttons_in_blocks(lesson["content"])
        if lesson.get("body"):
            hidden["body"] = without_lab_buttons(lesson["body"])
        lesson.update(hidden)
    except Exception:
        # A button too many is harmless; a lesson that does not open is not.
        frappe.log_error(frappe.get_traceback(), "solrtraining_material: lab button")
    return lesson
