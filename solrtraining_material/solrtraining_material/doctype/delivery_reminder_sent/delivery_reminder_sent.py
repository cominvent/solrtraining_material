# Copyright (c) 2026, Cominvent AS
# License: Apache-2.0

from frappe.model.document import Document
from frappe.utils import get_datetime

from solrtraining_material import mails, reminders


class DeliveryReminderSent(Document):
	"""What a Notification needs besides the fields: the dates in the mail's language
	(`{{ doc.day_text }}`), the instructor, and the card with the logo around the text.

	Worked out and never stored, so the row holds no wording."""

	@property
	def day_text(self) -> str:
		return reminders.day_text(get_datetime(self.starts), self.language)

	@property
	def weekday_text(self) -> str:
		return reminders.weekday_text(get_datetime(self.starts), self.language)

	@property
	def time_text(self) -> str:
		return reminders.time_text(get_datetime(self.starts), self.language)

	@property
	def instructor_name(self) -> str:
		return mails.instructor(self.batch)["name"]

	@property
	def instructor_email(self) -> str:
		return mails.instructor(self.batch)["email"]

	@property
	def card_open(self) -> str:
		return mails.site_card(self.batch_title)

	@property
	def card_close(self) -> str:
		return mails.CARD_CLOSE

	@property
	def has_labs(self) -> bool:
		return mails.laptop_facts(self.batch)["labs"]

	@property
	def laptop_box(self) -> str:
		"""The "get your laptop ready" box, empty when the training has no labs."""
		return mails.laptop_box_for(self.batch, self.link)
