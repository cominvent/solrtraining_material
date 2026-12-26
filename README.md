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
| Member of the one batch a lab zip was made for (manifest entry with `delivery`) | served, that zip only |
| Anyone else | 403 with a friendly page |

Access is **fail-closed**: a chapter missing from the manifest is staff-only, and
path traversal out of the material root is refused. Access is judged on the path the
file is read from, so `<chapter>/../<another chapter>/…` is judged as the other chapter.

### Where the files live

```
sites/<site>/private/material/solr10/material.json       ← manifest: chapter slug → course
sites/<site>/private/material/solr10/<chapter-slug>/…    ← deck (index.html, assets),
                                                            lab.html, lab-<slug>.zip
sites/<site>/private/material/solr10/assets/…            ← the shared bundle
```

**The Solr major version is a folder around the material** (`solr10`, later `solr11`),
served at `/material/solr10/<chapter-slug>/…`. Each version folder has its own
`material.json` and its own `assets/`, and a path is looked up in the manifest of its
own version and in no other. So the material of two Solr versions is served side by
side, a course of one version does not open the other's, and a deploy of one cannot
break the other. The same chapter slug means the same chapter in both.

The form without a version folder, `private/material/<chapter-slug>/…` with a
`material.json` beside the chapters, is still served, because the app and the material
are deployed separately and in either order.

`private/` is outside the web root, so nginx cannot serve these directly — every
request goes through the access check.

`material.json`:

```json
{
  "cloud-architecture": { "course": "solr-cloud-architecture" },
  "labs-2027-02-hkdir-tromso": {
    "delivery": "2027-02-hkdir-tromso",
    "chapters": ["first-hands-on", "indexing-basics"]
  }
}
```

`chapters` lists the labs in a batch's zip. It opens nothing; it is what hides the
download button below.

### Serving large assets

Set `SOLRTRAINING_MATERIAL_XACCEL` (e.g. `/protected-material`) and add a matching
`internal` nginx location pointing at the material directory; the app then returns
an `X-Accel-Redirect` and nginx streams the file. Without it, the app streams
the bytes itself — fine for decks and lab bundles.

## Whose copy it is

Every deck, lab page and lab zip is marked with the name of the person it is sent to,
while it is sent (`notice.py`; solrtraining.com issue 342):

- **A deck or a lab page** gets a first line in the © comment at its top,
  `Licensed to Kari Nordmann · 2027-02-17 · ref 3F9A-2B7C`, and
  `<meta name="st-licensed-to" content="Kari Nordmann">`. The deck's own script shows
  the name on its notice slide and in the footer of every slide, so a PDF made from the
  deck has it on every page.
- **A lab zip** gets `LICENSED-TO.txt` in its top folder: the same line with the
  training in it, and two sentences. `./labctl` prints the line when a lab starts.

The name is the account's full name. The e-mail address is never written; the
reference is eight characters of a hash of it, and finds the account again:

```python
# bench --site lms.solrtraining.com console
from solrtraining_material import notice
notice.whose("3F9A-2B7C")        # → the account(s) with that reference
```

It deters and proves nothing: the file can be deleted and the name edited. Staff copies
are marked too. The shared bundle under `/material/solr10/assets/` and pictures are not. A
marked file is always sent by the app itself, also when X-Accel is on (below): nginx
could only send the file as it is on disk. If marking fails, the file goes out
unmarked and the error is logged.

## The lab download button

A lab lesson has a button that downloads that one lab. A student of a batch whose own zip
holds the lab does not see it, since they have the lab from their training page
(cominvent/solrtraining.com#337). `lab_button.py` takes the link out of the LMS's answer for
that student; the lesson as stored is untouched. A lab that is not in the batch's zip keeps
its button, and so do self-paced students. The button is hidden only: the zip's address
still works for everyone with access to the course.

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
| `laptop_check` | `days_before_day_1` days before day 1 at 09:00, to every student of a training with labs who was enrolled before then |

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

The logo in the card is SolrTraining's (`solrtraining-mail-logo.png`), in every mail the
site sends, Frappe's own included. On every migrate `mails.install_mail_logo` uploads it as
a public file and sets it as **Brand Logo** on each outgoing Email Account, which Frappe
prefers to the site's logo; the login page and the LMS's menu keep the site's. The logo
spells the name, so `templates/emails/standard.html` wraps Frappe's template of that name
and leaves out the site name beside it.

The mail a student gets on enrolment is sent by the LMS. `enrolment_mail.html` replaces
its text: it is installed as the Email Template **Delivery Enrolment** on every migrate
(so an edit on the site is overwritten), and solrtraining.com's sync names it on each
batch. The LMS passes only the batch's own dates, which begin with the pre-course, so
the template asks `training_facts(name)` for the first day of class and the pre-course.
It is not set for the whole site, because the LMS renders it as the user who enrols and
only a Desk User may read an Email Template: a student enrolling themselves, or paying,
would get no mail. It is in English only, whatever the batch's `language`.

### The laptop

A training with labs needs a laptop that has Docker, the labs and their images on it
before the first day (cominvent/solrtraining.com#207). The instructions are on the
training page, which solrtraining.com's sync writes, and nowhere else. The mails carry
one framed box, `mails.laptop_box`: what to do in four lines, the day to have it done by
(the day before the first day of class) and a link to the training page.

| Mail | Carries |
|---|---|
| The enrolment mail | The box (`{{ t.laptop_box }}`) |
| `laptop_check` | The box (`{{ doc.laptop_box }}`), days ahead: a work laptop may need the IT department for Docker |
| `classroom_day` | One line, "Have you run `./labctl doctor`?", with the link |

All three depend on `labs` on the batch's Delivery Reminders, which the sync sets when a
chapter of the delivery has a lab that runs in Docker. Without it no mail mentions a
laptop. The box's wording is in `mails.LAPTOP`, one entry per language.

The training page links to the batch's own lab zip, which holds only the labs sold in it,
and to the Windows page. The doorman serves the zip to that batch's students and to staff:
its `material.json` entry is `{"delivery": "<slug>"}`, and the Delivery Reminders document
with that `delivery` names the batch. The Windows page is served like any chapter; its
entry is owned by every course.

### Texts and languages

Each rule's mail text is an `.html` file beside its Notification in
`solrtraining_material/notification/`, one per rule and language. English is the only
language today; a batch's `language` field on Delivery Reminders picks the text.
How to change a text or add a language is in [`AGENTS.md`](AGENTS.md).

## Certificates of training

A student who passes the exam of a delivery gets the delivery's certificate
(cominvent/solrtraining.com#293). It is the LMS's own `LMS Certificate`, for the batch as
a whole: it shows on the student's profile, downloads as a PDF, and the LMS mails the
student when it is made. What the LMS lacks is the rule: its button on a batch gives a
certificate to every student, whatever they scored. `certificates.py` is that rule.

solrtraining.com's `sync.py --delivery` writes one **Delivery Certificate** document per
`LMS Batch`: the exam (an `LMS Quiz`), the Print Format the certificate is drawn with,
and what the certificate says the training was (its name, days and hours, the modules
taught), which the Print Format reads. The Print Format itself is written by the sync
too; this app holds no design.

| When | What happens |
|---|---|
| A student of the batch submits the exam and passes | A job is queued, and within a minute the student has the certificate and the mail |
| Every hour | Every batch is gone through for whoever passed and has none: a result changed by hand, a student enrolled after passing |
| Somebody outside the batch passes (staff trying the exam) | Nothing |
| *Issue certificates* is switched off on the document | Nothing more is issued; certificates already issued stay |

A certificate is issued once per student and batch, and never taken back by this app.
It is not issued inside the student's own request: the LMS renders its mail there and
then from an Email Template, which a student may not read, and the insert would fail.

The mail's text is `certificate_mail.html`, installed as the Email Template **Training
Certificate** on every migrate (so an edit on the site is overwritten) and named in LMS
Settings as the *Certificate Email Template* while that field is empty. It replaces the
LMS's "Congratulations on getting certified!": a certificate of training certifies nobody.
The setting is the site's, so a certificate issued by hand for a course gets the same mail.

Badges need nothing from this app: an `LMS Badge` with a condition on `LMS Quiz
Submission` is awarded by the LMS itself, and the sync writes those.

## News about new courses: the student's choice

Marketing mail to a person needs that person's consent, so nobody is mailed about a new
course unless they have said yes. `news.py` keeps the answer on the User, off until the
student turns it on, with when and where it was last given (`st_course_news`,
`st_course_news_at`, `st_course_news_from`; the fields are made on every migrate).

The student meets the question in three places:

| Where | How |
|---|---|
| The sign-up form | An unticked box under the form's own fields: "Tell me by e-mail when new or updated courses are released. You can change this at any time." The form is the LMS's own (or Frappe's, when LMS Settings asks for neither a user category nor a custom text), with the box added by `templates/includes/course_news_signup.html`. A ticked box travels with the sign-up as `course_news=1`, and `news.lms_sign_up` saves it once the LMS has made the account |
| `/course-news` | A page that shows the answer and one button to change it. For whoever is signed in, and for anybody who follows a link from a mail, without logging in |
| The certificate mail | A student who has not said yes gets one more paragraph with a link to the page. The link asks; only the button on the page answers, so a mail scanner that opens every link cannot say yes for anybody |

The LMS's own profile page cannot take a field from an app: it is part of the LMS's
browser application. To give students a way to the page from inside the LMS, add a row
to **LMS Settings → Sidebar**: type *Route* or *External*, address `/course-news`.

This app sends no news. A script that does asks `news.subscribers()` for who may be
mailed (said yes, has logged in at least once, account enabled: a box ticked on the
sign-up form for an address that never logged in is no consent, since anybody can type
an address there), and puts `{{ course_news_link(user) }}` in the mail as its way out.
The link carries a key made from the site's `encryption_key`, good for that address and
this purpose only.

**Not tried on a site.** The tests stub Frappe, and the box and the page were tried in a
browser against the LMS's form (v16.8.0) with a stubbed server. After the first deploy,
check on the site: the box is on the sign-up form, a new account made with it ticked has
the field set on its User, `/course-news` shows and changes it, and the form still signs
up with the box unticked. Check `course_news_signup.html` on every LMS upgrade: if the
form changes so that the box finds no place, sign-up works as before, without the box.

## Discussion mails to the instructors

The LMS tells people about a post in a batch's discussion only inside the LMS: its
notification is of type Alert, which Frappe never mails. So when somebody writes there,
`discussions.py` mails the batch's instructors (cominvent/solrtraining-frappe#12), with
the post, a link to the discussion, and the writer's address as Reply-To. Students are not
mailed.

An instructor gets no mail about their own post, nor a second one about a post that
mentions them, which Frappe mails itself. To stop the mails, switch off *Enable Email
Notifications* in the instructor's Notification Settings; that stops Frappe's other
notification mails too. Discussions on a lesson are not covered.

## Temporary patches to Frappe LMS

`solrtraining_material/lms_patches.py` carries fixes that a released Frappe LMS does not
have yet. Today there is one: an enrolled student no longer sees the price of a course they
already have (cominvent/solrtraining-frappe#6).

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
pip install pytest werkzeug babel jinja2
python3 -m pytest tests -q
```

The tests stub the `frappe` module, so the access rules can be verified on a
laptop and in CI without a Frappe installation.

## Releasing

The version is `__version__` in `solrtraining_material/__init__.py` (semver). Merging a
PR that bumps it releases `vX.Y.Z`, and cominvent/solrtraining-frappe then gets a PR
that builds an LMS image with it and, after the build, one that deploys that image.
Details are in [`AGENTS.md`](AGENTS.md).

---
© Cominvent AS · licensed under the Apache License 2.0. Apache Solr is a trademark of the Apache Software
Foundation; solrtraining.com is an independent training provider.
