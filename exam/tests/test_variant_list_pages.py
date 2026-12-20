"""The list of variants is shown in pages, and an action brings the teacher back to the same page."""

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..models import ExamType, Variant


class VariantListPagesTests(TestCase):
    def setUp(self):
        User.objects.create_user("teacher", password="pass", is_staff=True)
        self.client = Client()
        self.client.login(username="teacher", password="pass")
        for number in range(30):
            Variant.objects.create(number=f"v{number:02}", exam_type=ExamType.OGE)
        self.page_two = "http://testserver/admin/variants/?exam_type=oge&page=2"
        self.variant = Variant.objects.first()

    def shown(self, url):
        return [v.number for v in self.client.get(url).context["variants"]]

    def test_list_is_split_into_pages(self):
        self.assertEqual(len(self.shown("/admin/variants/")), 25)
        self.assertEqual(self.shown("/admin/variants/?page=2"), ["v04", "v03", "v02", "v01", "v00"])

    def test_link_to_the_next_page_is_shown(self):
        self.assertContains(self.client.get("/admin/variants/"), "page=2")

    def test_actions_return_to_the_page_they_were_started_from(self):
        ids = {"ids": [self.variant.id]}
        actions = [
            (f"/admin/variants/{self.variant.id}/toggle/", {}),
            ("/admin/variants/bulk-toggle/", {**ids, "action": "hide"}),
            ("/admin/variants/bulk-delete/", ids),
            (f"/admin/variants/{Variant.objects.last().id}/delete/", {}),
        ]
        for url, data in actions:
            response = self.client.post(url, data, HTTP_REFERER=self.page_two)
            self.assertEqual(response["Location"], self.page_two, url)

    def test_foreign_or_missing_referer_leads_to_the_list(self):
        for referer in ("", "https://example.com/admin/variants/", "http://testserver/admin/students/"):
            response = self.client.post(f"/admin/variants/{self.variant.id}/toggle/", HTTP_REFERER=referer)
            self.assertEqual(response["Location"], "/admin/variants/", referer)
