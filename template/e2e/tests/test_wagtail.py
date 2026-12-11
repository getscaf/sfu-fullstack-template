"""Publish through the Wagtail admin and verify the result without a CMS session."""

import os
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from e2e.evidence import capture_screen, requested_captures

pytestmark = [
    pytest.mark.wagtail,
    pytest.mark.skipif(
        os.environ.get("SCAF_E2E_WAGTAIL") != "1", reason="Wagtail is disabled"
    ),
]


def test_wagtail_login_is_available(open_page, backend_url):
    page = open_page(backend_url)
    login = f"{backend_url}/cms/login/"
    assert page.goto(login).ok
    expect(page).to_have_url(login)
    # Wagtail's own login form, not a proxy or SSO page that also asks for a password.
    expect(
        page.locator("body#wagtail form.login-form input[name=password]")
    ).to_be_visible()


@pytest.mark.skipif(
    "E2E_WAGTAIL_USERNAME" not in os.environ,
    reason="Remote smoke has no publish fixture",
)
def test_editor_publishes_updated_intro(open_page, backend_url, public_url, nextjs):
    path = os.environ["E2E_WAGTAIL_PUBLIC_PATH"]
    public_page = f"{public_url}{path.rstrip('/') if nextjs else path}"
    edit_page = f"{backend_url}{os.environ['E2E_WAGTAIL_EDIT_PATH']}"
    login_page = f"{backend_url}/cms/login/"
    initial = os.environ["E2E_WAGTAIL_FIXTURE_MARKER"]
    if "wagtail-published" in requested_captures():
        updated = "This introduction was published through the Wagtail admin."
    else:
        updated = f"Scaf E2E published content {uuid4().hex}"
    assert updated != initial

    visitor = open_page(public_url)
    assert visitor.goto(public_page).ok
    expect(visitor).to_have_url(public_page)
    expect(visitor.get_by_text(initial, exact=True)).to_be_visible()
    expect(visitor.get_by_text(updated, exact=True)).to_have_count(0)

    editor = open_page(backend_url)
    assert editor.goto(login_page).ok
    expect(editor).to_have_url(login_page)
    editor.locator("input[name=username]").fill(os.environ["E2E_WAGTAIL_USERNAME"])
    editor.locator("input[name=password]").fill(os.environ["E2E_WAGTAIL_PASSWORD"])
    editor.get_by_role("button", name="Sign in", exact=True).click()

    assert editor.goto(edit_page).ok
    expect(editor).to_have_url(edit_page)
    intro = editor.locator("textarea[name=intro]")
    expect(intro).to_have_value(initial)
    intro.fill(updated)
    publish = editor.get_by_role("button", name="Publish", exact=True)
    if not publish.is_visible():
        editor.get_by_role("button", name="More actions", exact=True).click()
    with editor.expect_response(
        lambda response: response.request.method == "POST" and response.url == edit_page
    ) as submitted:
        publish.click()
    assert submitted.value.status in (
        302,
        303,
    ), "Wagtail did not redirect after publishing"

    reader = open_page(public_url)
    assert reader.goto(public_page).ok
    expect(reader).to_have_url(public_page)
    expect(reader.get_by_text(updated, exact=True)).to_be_visible(timeout=15_000)
    capture_screen(reader, "wagtail-published")
