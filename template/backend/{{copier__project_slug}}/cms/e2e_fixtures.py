"""Create and retire Wagtail data owned by one local browser test run."""

import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.urls import reverse
from wagtail.models import GroupPagePermission, Page, PageLogEntry, Site

from .models import ContentPage

FIXTURE_TITLE = "Browser test fixture"


class FixtureCommand(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("--run-key", required=True)
        parser.add_argument("--email", required=True)


def fixture_name(run_key, email):
    if not settings.DEBUG or settings.SETTINGS_MODULE != "config.settings.local":
        raise CommandError(
            "E2E fixtures require config.settings.local with DEBUG enabled."
        )
    if not re.fullmatch(r"[0-9a-f]{24}", run_key):
        raise CommandError(
            "E2E fixture run keys must be 24 lowercase hexadecimal characters."
        )
    name = f"scaf-e2e-{run_key}"
    if email != f"{name}@example.test":
        raise CommandError("Use the exact run-owned example.test email address.")
    return name


def lock_root():
    try:
        site = Site.objects.select_for_update().get(is_default_site=True)
        return Page.objects.select_for_update().get(pk=site.root_page_id)
    except (Site.DoesNotExist, Page.DoesNotExist):
        raise CommandError(
            "Initialize the default Wagtail site before running E2E."
        ) from None


def owned_records(root, name, email):
    user = get_user_model().objects.filter(username=name).first()
    group = Group.objects.filter(name=name).first()
    page = root.get_children().filter(slug=name).first()
    if all(record is None for record in (user, group, page)):
        return None
    if (
        not all(record is not None for record in (user, group, page))
        or user.email != email
        or user.is_superuser
        or page.specific_class is not ContentPage
        or page.title != FIXTURE_TITLE
        or page.owner_id != user.pk
        or page.numchild
        or list(group.user_set.values_list("pk", flat=True)) != [user.pk]
        or list(user.groups.values_list("pk", flat=True)) != [group.pk]
        or Page.objects.filter(owner=user).exclude(pk=page.pk).exists()
        or GroupPagePermission.objects.filter(group=group).exclude(page=page).exists()
    ):
        raise CommandError(
            "E2E fixture records conflict with the expected run ownership."
        )
    return user, group, page.specific


@transaction.atomic
def seed(run_key, email, password):
    name = fixture_name(run_key, email)
    if not password or len(password) < 24:
        raise CommandError("Provide the generated run password on standard input.")
    root = lock_root()
    marker = f"Scaf E2E fixture {run_key}"
    records = owned_records(root, name, email)
    if records:
        user, _, page = records
        if page.intro != marker or not page.live or not user.check_password(password):
            raise CommandError(
                "Clean up the existing E2E fixture before seeding this run again."
            )
    else:
        user = get_user_model().objects.create_user(
            username=name, email=email, password=password
        )
        group = Group.objects.create(name=name)
        group.permissions.add(
            Permission.objects.get(
                content_type__app_label="wagtailadmin", codename="access_admin"
            )
        )
        user.groups.add(group)
        page = root.add_child(
            instance=ContentPage(
                title=FIXTURE_TITLE, slug=name, intro=marker, owner=user, live=False
            )
        )
        for codename in ("change_page", "publish_page"):
            GroupPagePermission.objects.create(
                group=group,
                page=page,
                permission=Permission.objects.get(
                    content_type__app_label="wagtailcore", codename=codename
                ),
            )
        page.save_revision(user=user).publish(user=user)
    return {
        "USERNAME": name,
        "EDIT_PATH": reverse("wagtailadmin_pages:edit", args=[page.pk]),
        "PUBLIC_PATH": page.get_url_parts()[2],
        "FIXTURE_MARKER": marker,
    }


@transaction.atomic
def cleanup(run_key, email):
    name = fixture_name(run_key, email)
    records = owned_records(lock_root(), name, email)
    if records:
        user, group, page = records
        page_id = page.pk
        page.delete()
        # Wagtail keeps page audit history after deletion, including the
        # deletion event itself. Retire only the verified fixture page's logs.
        PageLogEntry.objects.filter(page_id=page_id).delete()
        group.delete()
        user.delete()
