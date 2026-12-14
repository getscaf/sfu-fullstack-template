"""Check local fixture cleanup against Wagtail's retained audit history."""

from django.test import TestCase, override_settings
from wagtail.log_actions import log
from wagtail.models import PageLogEntry, Site

from ..e2e_fixtures import cleanup, seed


class E2EFixtureTests(TestCase):
    @override_settings(DEBUG=True, SETTINGS_MODULE="config.settings.local")
    def test_cleanup_removes_fixture_history_and_preserves_other_page_history(self):
        root = Site.objects.get(is_default_site=True).root_page
        example = root.get_children().get(slug="example")
        log(instance=example, action="wagtail.edit")
        example_history = set(
            PageLogEntry.objects.filter(page_id=example.pk).values_list("pk", flat=True)
        )
        self.assertTrue(example_history)

        key = "1234567890abcdef12345678"
        slug = f"scaf-e2e-{key}"
        email = f"{slug}@example.test"
        seed(key, email, "synthetic-browser-proof-password")
        page_id = root.get_children().get(slug=slug).pk
        self.assertTrue(PageLogEntry.objects.filter(page_id=page_id).exists())
        cleanup(key, email)
        cleanup(key, email)
        self.assertFalse(PageLogEntry.objects.filter(page_id=page_id).exists())
        self.assertEqual(
            set(
                PageLogEntry.objects.filter(page_id=example.pk).values_list(
                    "pk", flat=True
                )
            ),
            example_history,
        )
