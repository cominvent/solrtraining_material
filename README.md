# solrtraining_material

A small [Frappe](https://frappeframework.com) app that serves static course
material (slide decks, lab instructions, lab bundles) at `/material/…` on a [Frappe LMS](https://github.com/frappe/lms) site, behind the
site's own login and course access.

It contains **no course content** — only the doorman. The material itself is
deployed separately as files.

## How it works

The app registers a `page_renderer`, so Frappe asks it first for every website
path. It answers only for `/material/…`:

| Visitor | Result |
|---|---|
| Not logged in | 302 to `/login?redirect-to=…` |
| Staff (System Manager · Course Creator · Moderator · LMS Admin) | served |
| Enrolled in the course that owns the chapter (`LMS Enrollment`) | served |
| Member of a batch that includes that course (`LMS Batch Enrollment` + `Batch Course`) | served |
| Anyone else | 403 with a friendly page |

Access is **fail-closed**: a chapter missing from the manifest is staff-only, and
path traversal out of the material root is refused.

### Where the files live

```
sites/<site>/private/material/material.json       ← manifest: chapter slug → course
sites/<site>/private/material/<chapter-slug>/…    ← deck (index.html, assets),
                                                     lab.html, lab-<slug>.zip
```

`private/` is outside the web root, so nginx cannot serve these directly — every
request goes through the access check.

`material.json`:

```json
{
  "cloud-architecture": { "course": "solr-cloud-architecture" }
}
```

### Serving large assets

Set `SOLRTRAINING_MATERIAL_XACCEL` (e.g. `/protected-material`) and add a matching
`internal` nginx location pointing at the material directory; the app then returns
an `X-Accel-Redirect` and nginx streams the file. Without it, the app streams
the bytes itself — fine for decks and lab bundles.

## Reminders and pre-course nudges

The app also sends the reminders of a delivery (cominvent/solrtraining-frappe#24).
solrtraining.com's `sync.py --delivery` writes one **Delivery Reminders** document per
`LMS Batch`, from the delivery file: which rules are on, their offsets, the pre-course
courses and dates, and the first day of class. Everything else is read from the LMS, so
a class moved by hand moves its reminder: classroom days from the batch timetable (on or
after the first day, and not a day with a live class, even if part of that day is taught
in the room; without a first day, none), live classes from `LMS Live Class`, students from `LMS Batch Enrollment`, progress from `LMS Enrollment`.

Every hour `solrtraining_material.reminders.run` works out what is due and inserts
one **Delivery Reminder Sent** per student and occasion. That insert is what sends the
mail: a standard Notification of this app (`solrtraining_material/notification/`)
fires on New with the rule's text. The row's `key` is unique, so nothing goes twice,
except that a live class moved after its reminder is reminded again. A row means the mail
was handed to Frappe: if a mail then fails, Frappe says so in the Error Log or the Email
Queue, and it is not tried again. A
mail is sent only between its due time and the start of its occasion; if the job was
down past that, it is dropped, not sent late. The job is hourly, so a mail due at 11:30
goes at 12:00.

Mails go out **from 08:00 until 20:00 in the batch's time zone** (constants in
`reminders.py`). One that falls due outside that waits for the morning. If the morning
leaves less than an hour before the start, it goes at 19:00 the evening before it was
due (or 19:00 the same day for a late class) instead of being lost.

| Rule | Sent |
|---|---|
| `classroom_day` | `days_before` days before each classroom day, at `at` |
| `live_class` | `hours_before` hours before each live class |
| `precourse_not_started` | `days_after_enrolment` days after enrolment (or after the pre-course's start date, if that is later), or at once if day 1 is nearer, to a student with no progress in any pre-course course |
| `precourse_not_completed` | `days_before_day_1` days before day 1 at 09:00, to a student who has not completed every pre-course course |

The LMS's own "batch starts tomorrow" and "your class is today" jobs are stopped after
every migrate (`after_migrate`), so a student never gets both.

### The look, the signature, and the enrolment mail

Every mail is signed by the batch's first instructor (`Kari Nordmann, Solrtraining.com`),
gives that instructor's address for questions, and calls what the student attends a
*training*, never a batch. The mail address and name are those of the instructor's User.
Replies still go to the address of the outgoing Email Account.

The LMS puts its own mails in a card with the site's logo; a Notification cannot ask for
that, so `mails.py` builds the same card (`doc.card_open`, `doc.card_close`) with the
class names of Frappe's mail style sheet.

The mail a student gets on enrolment is sent by the LMS. `enrolment_mail.html` replaces
its text: it is installed as the Email Template **Delivery Enrolment** on every migrate
(so an edit on the site is overwritten), and solrtraining.com's sync names it on each
batch. The LMS passes only the batch's own dates, which begin with the pre-course, so
the template asks `training_facts(name)` for the first day of class and the pre-course.
It is not set for the whole site, because the LMS renders it as the user who enrols and
only a Desk User may read an Email Template: a student enrolling themselves, or paying,
would get no mail. It is in English only, whatever the batch's `language`.

### The texts, and another language

The texts are the `.html` files beside each notification, one per rule and language.
Change the file, copy it into `message` in the `.json` (a test compares them) and bump
`modified` there, or the next migrate keeps the old text. They are HTML because Frappe
converts Markdown *before* it runs Jinja, and two field names with an underscore on one
line then become emphasis and break the template.

Frappe 16 does not translate a Notification to the recipient's language: it renders the
one text there is. So the language is a field, `language`, on Delivery Reminders (one per
batch, English by default), copied to each Delivery Reminder Sent, and each Notification's
condition names its rule and its language. The log row holds no wording, only facts;
`doc.day_text`, `doc.weekday_text` and `doc.time_text` write its date in its language. To
add one, Norwegian for instance:

1. Add `nb` with its day pattern (`EEEE d. MMMM`) to `LANGUAGES` in `reminders.py`, and to
   the options of `language` in `delivery_reminders.json`.
2. Copy the four notification folders under new names, with
   `doc.language == "nb"` in the condition, and translate subject and text.

A test fails unless every language has exactly one text for every rule. To go by each
student's own language instead, set `language` per student in `due()`.

## Install

```sh
bench get-app https://github.com/cominvent/solrtraining_material
bench --site <site> install-app solrtraining_material
```

In a `frappe_docker` image build, add it to `apps.json`.

## Granting a class access to a chapter's material

Add the course to the students' `LMS Batch` in the LMS UI (Batch → Courses) —
everyone in that batch can open that chapter's material immediately, no per-student work.

## Tests

```sh
python3 tests/test_renderer.py     # or: pytest -q
```

The tests stub the `frappe` module, so the access rules can be verified on a
laptop and in CI without a Frappe installation.

---
© Cominvent AS · licensed under the Apache License 2.0. Apache Solr is a trademark of the Apache Software
Foundation; solrtraining.com is an independent training provider.
