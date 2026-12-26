"""/course-news: the student's choice about news of new courses (news.py)."""
import frappe

from solrtraining_material import news

no_cache = 1
sitemap = 0


def get_context(context):
    user, key = frappe.form_dict.get("user"), frappe.form_dict.get("key")
    account, _source = news.who(user, key)
    context.title = "News about courses"
    context.account = account
    context.on = bool(account) and news.course_news_wanted(account)
    # sent back with the button, so that a link from a mail keeps working without a login
    context.link_user, context.link_key = (user, key) if account and user and key else ("", "")
    context.login = "/login?redirect-to=" + news.PAGE
    return context
