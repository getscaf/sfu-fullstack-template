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


def wagtail_login_form(page, login_url):
    """Return Wagtail's login form and its sign-in button, checked before use.

    A proxy or SSO page can also ask for a password, so require exactly one
    Wagtail login form. The button that is clicked must be an enabled submit
    button that POSTs to the backend's login URL, so credentials never go into
    a URL or to another address, and a click really signs in.
    """
    form = page.locator("body#wagtail form.login-form").filter(
        has=page.locator("input[name=password]")
    )
    expect(form).to_have_count(1)
    button = form.get_by_role("button", name="Sign in", exact=True)
    expect(button).to_have_count(1)
    # A present override counts even when empty: Chromium treats an empty or
    # invalid formmethod as GET, and an empty formaction as the page's URL.
    submits, owned, method, action = button.evaluate("""button => {
            const form = button.form;
            const submitter = ["submit", "image"].includes(button.type);
            const own = (name) => button.hasAttribute(name);
            const formaction = button.getAttribute("formaction");
            return [
                submitter && !button.matches(":disabled"),
                Boolean(form && form.matches("body#wagtail form.login-form")),
                own("formmethod")
                    ? button.formMethod
                    : form ? form.method : "get",
                own("formaction")
                    ? formaction ? new URL(formaction, document.baseURI).href : document.URL
                    : form ? form.action : "",
            ];
        }""")
    assert submits, "The sign-in button is disabled or does not submit the form"
    assert owned, "The sign-in button submits a different form"
    assert method == "post", f"The sign-in button submits with {method.upper()}"
    assert action == login_url, f"The sign-in button posts to {action}, not {login_url}"
    return form, button


def sign_in(page, login_url, username, password):
    """Sign in through Wagtail's login form without leaking the credentials.

    The form is checked before anything is typed. The browser then sends the
    login POST only to login_url and does not follow a 307 or 308 redirect,
    which would replay the credentials to the redirect target. Wagtail's own
    302 becomes a GET, so it is passed back to the browser unchanged.
    """
    form, button = wagtail_login_form(page, login_url)
    handled = []

    def submit(route):
        if route.request.method != "POST":
            route.fallback()
            return
        response = route.fetch(max_redirects=0)
        if response.status in (307, 308):
            handled.append(response.headers.get("location") or "an unknown address")
            route.abort()
        else:
            handled.append(None)
            route.fulfill(response=response)

    page.route(login_url, submit)
    try:
        form.locator("input[name=username]").fill(username)
        form.locator("input[name=password]").fill(password)
        button.click()
        # Route handlers run while Playwright waits, so wait for this one.
        for _ in range(300):
            if handled:
                break
            page.wait_for_timeout(50)
    finally:
        page.unroute(login_url, submit)
    assert handled, "The sign-in button did not send a login POST"
    assert (
        handled[0] is None
    ), f"The login POST was redirected with its body to {handled[0]}"
    # Wait only until the browser has left the login page; waiting for every
    # dashboard asset to load is not needed and can stall behind a port-forward.
    page.wait_for_url(lambda url: url != login_url, wait_until="commit")


def test_wagtail_login_is_available(open_page, backend_url):
    page = open_page(backend_url)
    login = f"{backend_url}/cms/login/"
    assert page.goto(login).ok
    expect(page).to_have_url(login)
    form, _ = wagtail_login_form(page, login)
    expect(form.locator("input[name=password]")).to_be_visible()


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
    sign_in(
        editor,
        login_page,
        os.environ["E2E_WAGTAIL_USERNAME"],
        os.environ["E2E_WAGTAIL_PASSWORD"],
    )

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
