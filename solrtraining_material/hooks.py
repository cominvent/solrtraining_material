app_name = "solrtraining_material"
app_title = "SolrTraining Material"
app_publisher = "Cominvent AS"
app_description = "Serves solrtraining.com slide decks behind Frappe LMS access control"
app_email = "jh@cominvent.com"
app_license = "Apache-2.0"

# Frappe asks custom renderers first for every website path; ours answers only
# for /material/… (see renderer.MaterialRenderer.can_render).
page_renderer = ["solrtraining_material.renderer.MaterialRenderer"]

# Reminders and pre-course nudges of a delivery (cominvent/solrtraining-frappe#24).
# They replace the LMS's own daily reminders, which are stopped after every migrate.
after_install = [
	"solrtraining_material.reminders.stop_lms_reminders",
	"solrtraining_material.mails.install_enrolment_mail",
	"solrtraining_material.certificates.install_certificate_mail",
	"solrtraining_material.mails.install_mail_logo",
	"solrtraining_material.news.install_fields",
]
after_migrate = after_install
# For the enrolment mail's template, and the certificate mail's
jinja = {
	"methods": [
		"solrtraining_material.mails.training_facts",
		"solrtraining_material.mails.instructor",
		# For any mail: the student's choice about news of new courses, and the link to it
		"solrtraining_material.news.course_news_wanted",
		"solrtraining_material.news.course_news_link",
	]
}
# A log row or a batch's settings must not stop anyone deleting the batch or the student.
ignore_links_on_delete = ["Delivery Reminders", "Delivery Reminder Sent", "Delivery Certificate"]
scheduler_events = {
	"hourly": ["solrtraining_material.reminders.run", "solrtraining_material.certificates.run"],
}

# The LMS never mails a post in a batch's discussion (cominvent/solrtraining-frappe#12).
doc_events = {
	"Discussion Reply": {"after_insert": "solrtraining_material.discussions.mail_instructors"},
	# A student who passes a delivery's exam gets its certificate of training
	# (cominvent/solrtraining.com#293); certificates.py says why it is queued.
	"LMS Quiz Submission": {"on_update": "solrtraining_material.certificates.on_submission"},
}

# TEMPORARY PATCH of Frappe LMS (cominvent/solrtraining-frappe#6): hide the course price
# from enrolled students. lms_patches.py says why, and when to remove it.
override_whitelisted_methods = {
	"lms.lms.utils.get_courses": "solrtraining_material.lms_patches.get_courses",
	"lms.lms.utils.get_course_details": "solrtraining_material.lms_patches.get_course_details",
	"lms.lms.utils.get_batch_courses": "solrtraining_material.lms_patches.get_batch_courses",
	"lms.lms.utils.get_related_courses": "solrtraining_material.lms_patches.get_related_courses",
	"lms.lms.utils.get_program_details": "solrtraining_material.lms_patches.get_program_details",
	"lms.lms.api.get_my_courses": "solrtraining_material.lms_patches.get_my_courses",
	# Not a patch, and stays: a student whose batch has its own labs zip does not see the
	# download button of the single lab (cominvent/solrtraining.com#337).
	"lms.lms.utils.get_lesson": "solrtraining_material.lab_button.get_lesson",
	# Not a patch, and stays: the sign-up form's box about news of new courses
	# (cominvent/solrtraining.com#343). Both sign-ups, since the LMS shows Frappe's form
	# when LMS Settings asks for neither a user category nor a custom text.
	"lms.lms.user.sign_up": "solrtraining_material.news.lms_sign_up",
	"frappe.core.doctype.user.user.sign_up": "solrtraining_material.news.frappe_sign_up",
}

# The sign-up form, with the box about news of new courses added to the LMS's own form.
# Frappe takes the last app's answer; this app is installed after the LMS.
signup_form_template = "solrtraining_material.news.signup_template"
