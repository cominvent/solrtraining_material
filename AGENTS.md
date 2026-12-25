# AGENTS.md

Guidance for AI agents working in this repository. What the app does for its users
is in [`README.md`](README.md); this file is how to change it safely.

## What this repo is

`solrtraining_material` is a small Frappe app installed on **lms.solrtraining.com**
(Frappe LMS, Frappe 16). It does seven things, and carries temporary LMS fixes:

- **the material doorman** (`renderer.py`): serves decks, lab pages and lab bundles at
  `/material/…` only to staff and to students enrolled in the owning course;
- **the student's name on each copy** (`notice.py`): a line in the © comment and a
  `<meta>` in every deck and lab page, `LICENSED-TO.txt` in every lab zip;
- **delivery reminders** (`reminders.py`, the doctypes and notifications): hourly mails
  before classroom days and live classes, and pre-course nudges;
- **certificates of training** (`certificates.py`, the Delivery Certificate doctype): an
  `LMS Certificate` for each student of a batch who passes the batch's exam;
- **discussion mails** (`discussions.py`): a mail to a batch's instructors for each post
  in its discussion;
- **the lab download button** (`lab_button.py`): hidden from students who have the lab in
  their batch's own zip;
- **the choice about news of new courses** (`news.py`): the student's consent to marketing
  mail, asked on the sign-up form, kept on the User and changed at `/course-news`;
- **temporary patches to Frappe LMS** (`lms_patches.py`): small fixes carried only until
  a released LMS has them.

It holds no course content. Related repositories:

| Repo | Owns |
|---|---|
| `cominvent/solrtraining-frappe` | The LMS image (`apps.json` pins this app to a release tag) and its deployment. Read its `AGENTS.md` before touching anything there |
| `cominvent/solrtraining.com` | Course content, and `sync.py`, which uploads the material files and writes `material.json`, the Delivery Reminders and Delivery Certificate documents, and the certificate's Print Format |

## Layout

| Path | Holds |
|---|---|
| `solrtraining_material/__init__.py` | `__version__`, the only place the version is written |
| `solrtraining_material/hooks.py` | `page_renderer`, the hourly job, `after_install`/`after_migrate`, `doc_events` |
| `solrtraining_material/renderer.py` | Routing, access rules, path safety, X-Accel-Redirect |
| `solrtraining_material/notice.py` | Marks a served page or zip with the name of the signed-in user. Pure but for `licensee()` and `whose()`. The marks (the comment's form, `st-licensed-to`, `LICENSED-TO.txt`) are an agreement with solrtraining.com's `content-db/notice.py`, `slides/theme/plugins/chrome.js` and `labs/bin/labctl.py`: change them on both sides |
| `solrtraining_material/reminders.py` | `due()` (pure, no Frappe) decides what is due; `run()`/`send_for()` read the LMS and insert log rows |
| `solrtraining_material/certificates.py`, `certificate_mail.html` | `due()` (pure, no Frappe) decides who gets a certificate; `on_submission` queues, `run()`/`issue()` read the LMS and insert; the mail the LMS sends with it |
| `solrtraining_material/discussions.py`, `discussion_mail.html` | Who is mailed about a discussion post, and the text |
| `solrtraining_material/lab_button.py` | Stands in for the LMS's `get_lesson` and takes the lab download link out of it for those students. Finds the link by its address, `/material/solr<N>/<chapter>/lab-<chapter>.zip` (the version folder is optional), which solrtraining.com's sync writes. Check it on an LMS upgrade |
| `solrtraining_material/news.py`, `www/course-news.html`, `www/course_news.py`, `templates/signup_*.html`, `templates/includes/course_news_signup.html` | The student's choice about news of new courses: the fields on User, the page, the box on the sign-up form, and the stand-ins for the LMS's and Frappe's `sign_up`. Check the box on an LMS upgrade |
| `solrtraining_material/lms_patches.py` | Temporary fixes to Frappe LMS, wired in `hooks.py`; each says its issue and when to remove it |
| `solrtraining_material/mails.py`, `enrolment_mail.html` | What the student mails share: the logo card, the instructor's signature, and the enrolment mail installed as an Email Template on every migrate |
| `solrtraining_material/solrtraining-mail-logo.png`, `templates/emails/standard.html` | The logo in every mail, set on the outgoing Email Accounts on every migrate, and the wrapper around Frappe's own mail template that leaves out the site's name beside it. Check the wrapper on a Frappe upgrade |
| `solrtraining_material/solrtraining_material/doctype/` | Delivery Reminders, its course rows, Delivery Reminder Sent (the log), Delivery Certificate |
| `solrtraining_material/solrtraining_material/notification/` | One standard Notification per rule and language: `.json` plus its `.html` text |
| `tests/` | Offline tests with a stubbed `frappe` module |
| `.github/workflows/` | `test.yml` on every PR; `release.yml` on every push to `main` |

## Rules

- **Access fails closed.** A chapter missing from the `material.json` of its Solr version folder is staff-only, a
  lab zip whose delivery has no Delivery Reminders document is too, and a
  path that resolves outside the material root is refused. Any change to `renderer.py`
  keeps both, with a test for what it adds.
- **Marking never costs the page, and never writes an e-mail address.** `_marked` in
  `renderer.py` catches and logs everything and then sends the file as it is. A name is
  cleaned (`notice.clean`) before it is written into a comment or an attribute.
- **Keep `due()` free of Frappe** so reminder logic stays testable offline. Put LMS reads
  in `send_for()`.
- **A reminder is never sent twice or late.** The log row's `key` is unique, and a mail
  whose occasion has started is dropped. Keep both when changing the rules.
- **A certificate never costs the exam, and is not issued in the student's request.**
  `on_submission` runs inside the student's own submission, so it catches and logs
  everything and only queues. The insert happens in the queued job and the hourly one,
  as Administrator: the LMS renders the certificate mail from an Email Template, which a
  student may not read. Keep `due()` free of Frappe, as for the reminders.
- **A discussion mail never costs the post.** `mail_instructors` runs inside the student's
  own request, so it catches and logs everything.
- **Hiding the lab button never costs the lesson.** `lab_button.get_lesson` answers every
  lesson view, so it catches and logs everything and then shows the lesson as it was.
- **News of new courses is off until the student says yes, and the box never costs the
  sign-up.** The box on the form is never ticked for anybody, a link in a mail only opens
  the page (the button answers, by POST), and `news._signed_up` returns the LMS's reply
  untouched: it must not tell a guest whether an address has an account. Whoever mails
  about a release asks `news.subscribers()` and nothing else.
- **An LMS patch is temporary and says so.** It goes in `lms_patches.py` with its issue,
  the LMS version it is for and when to remove it, and it wraps the LMS's method instead of
  copying it. Report the bug upstream too. Go through the file on every LMS upgrade.
- **No runtime dependencies.** The app uses what the bench ships (frappe, werkzeug,
  babel). In `pyproject.toml`, only `version` may be `dynamic`; a dynamic
  `dependencies` breaks `bench init`.
- **Doctype or Notification JSON changed → bump its `modified`.** Otherwise `bench migrate`
  keeps the old definition on the site.
- Work on a branch and open a PR. Do not push to `main` or merge: merging can release
  (below), and that is Jan's call.

## Tests

```sh
pip install pytest werkzeug babel jinja2
python3 -m pytest tests -q
```

CI runs the same on every PR. Without babel and jinja2 the test that renders the mails
as Frappe would is skipped.
There is no local Frappe site; a change that needs a real bench (doctype changes,
migrations) can only be tried on Jan's machine or after deploy, so say so in the PR.

## Changing a mail text

1. Edit the `.html` beside the Notification.
2. Copy the same text into `message` in its `.json`; a test compares the two.
3. Bump `modified` in the `.json`.

The texts are HTML, not Markdown: Frappe converts Markdown before it runs Jinja, and two
field names with an underscore on one line become emphasis and break the template. The
log row carries facts only; `doc.day_text`, `doc.weekday_text` and `doc.time_text` format
its date in its language.

## Adding a language

Frappe 16 renders a Notification in the one text it has, so each language is its own set
of Notifications, chosen by the batch's `language` (copied to each log row). For
Norwegian, for instance:

1. Add `nb` with its day pattern (`EEEE d. MMMM`) to `LANGUAGES` in `reminders.py`, and
   to the options of `language` in `delivery_reminders.json` (bump `modified`).
2. Copy the notification folders, one per rule, under new names, with `doc.language == "nb"` in the
   condition, and translate subject and text.

3. Add the language to `LAPTOP` in `mails.py`, the box three of the mails share.

A test fails unless every language has exactly one text for every rule. To go by each
student's language instead of the batch's, set `language` per student in `due()`.

## Releasing and rolling out

The version is semver in `__version__`. Bump it in the PR that should ship:

| Bump | When |
|---|---|
| patch | A fix, a text change |
| minor | A new feature, rule, doctype field or language |
| major | A change that needs a manual step on the site |

Merging to `main` with a version that has no tag yet makes the **Release** workflow
run the tests, tag `vX.Y.Z`, create a GitHub release with generated notes, and send a
`repository_dispatch` to `cominvent/solrtraining-frappe` (secret `FRAPPE_DISPATCH_TOKEN`,
a fine-grained token with *Contents: read and write* there; without it that repo's daily
check finds the release within a day). A merge that does not change the version
releases nothing. Never tag or create a release by hand.

In solrtraining-frappe two PRs follow, both Jan's to merge:

1. **Build solrtraining_material vX.Y.Z** pins `apps.json`. Merging builds the image.
2. **Run image version-16-N** sets `CUSTOM_TAG`. Merging deploys and runs `bench migrate`.

So a merged release is not live until both are merged. Before saying a change is
live, check with solrtraining-frappe's `lms-health` skill.

## Production

The app runs only on the production LMS; there is no staging. Only Jan's machine can
reach the droplet; how to run bench commands there is in solrtraining-frappe's
`lms-ops` skill. `solrtraining_material.reminders.send_for` sends whatever is due for a
batch right away, to real students, so never run it to "test" on production; test
reminder logic through `due()` instead.
