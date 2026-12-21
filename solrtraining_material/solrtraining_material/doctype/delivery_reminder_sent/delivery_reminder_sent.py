# Copyright (c) 2026, Cominvent AS
# License: Apache-2.0

from frappe.model.document import Document
from frappe.utils import get_datetime

from solrtraining_material import reminders


class DeliveryReminderSent(Document):
	"""The dates of a mail, written in its language: `{{ doc.day_text }}` in a Notification.

	Worked out from `starts` and never stored, so the row holds no wording."""

	@property
	def day_text(self) -> str:
		return reminders.day_text(get_datetime(self.starts), self.language)

	@property
	def weekday_text(self) -> str:
		return reminders.weekday_text(get_datetime(self.starts), self.language)

	@property
	def time_text(self) -> str:
		return reminders.time_text(get_datetime(self.starts), self.language)
