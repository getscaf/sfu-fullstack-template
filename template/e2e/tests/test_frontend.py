"""Exercise starter navigation and the real anonymous browser GraphQL exchange."""

import warnings

from playwright.sync_api import expect

from e2e.evidence import capture_screen


def test_starter_navigation(open_page, nextjs, public_url, backend_url):
    page = open_page(public_url)
    if nextjs:
        # Dismiss this development notice through the UI so it cannot intercept
        # navigation. A runtime-error overlay still fails the scenario.
        version_notice = (
            page.locator("nextjs-portal")
            .get_by_role("dialog", name="Security Insight")
            .get_by_role(
                "heading", name="Upgrade Next.js to a safe version.", exact=True
            )
        )

        def dismiss_version_notice():
            warnings.warn(
                "Next.js reported a development security insight. Check the installed version "
                "against the Next.js security advisories.",
                stacklevel=2,
            )
            page.keyboard.press("Escape")

        page.add_locator_handler(version_notice, dismiss_version_notice, times=1)
        with page.expect_response(
            lambda response: (
                response.url == f"{backend_url}/graphql/"
                and response.request.method == "POST"
                and (response.request.post_data_json or {}).get("operationName") == "Me"
            ),
            timeout=30_000,
        ) as request:
            assert page.goto(f"{public_url}/").ok
        assert request.value.status == 200
        assert "User is not logged in." in {
            error["message"] for error in request.value.json().get("errors", [])
        }
    else:
        assert page.goto(f"{public_url}/").ok
    expect(page).to_have_url(f"{public_url}/")
    assert_starter_content(page, nextjs, "Home Page")
    capture_screen(page, "home")

    about_path = "/about" if nextjs else "/about/"
    about_url = f"{public_url}{about_path}"
    page.get_by_role("navigation").get_by_role("link", name="About", exact=True).click()
    expect(page).to_have_url(about_url)
    assert_starter_content(page, nextjs, "About Page")
    capture_screen(page, "about")

    assert page.goto(about_url).ok
    expect(page).to_have_url(about_url)
    assert_starter_content(page, nextjs, "About Page")


def assert_starter_content(page, nextjs, heading):
    if nextjs:
        expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible(
            timeout=15_000
        )
    else:
        expect(
            page.get_by_text("Welcome to your brand-new", exact=False)
        ).to_be_visible()
