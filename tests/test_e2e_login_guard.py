"""Check the Wagtail sign-in guard against how real Chromium submits forms."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from template.e2e.run import browser_environment

TEMPLATE = Path(__file__).resolve().parents[1] / "template"
LOGIN = "http://backend.test/cms/login/"
WAGTAIL = (
    '<body id="wagtail" class="login"><form class="login-form" action="/cms/login/" '
    'method="post"><input name="username"><input type="password" name="password">'
    '<button type="submit"><em>Sign in</em></button></form></body>'
)
CASES = {
    "wagtail": WAGTAIL,
    "no form method": WAGTAIL.replace(' method="post"', ""),
    "button formmethod get": WAGTAIL.replace(
        'type="submit"', 'type="submit" formmethod="get"'
    ),
    # Chromium treats a present but empty formmethod as GET, not as absent.
    "button formmethod empty": WAGTAIL.replace(
        'type="submit"', 'type="submit" formmethod=""'
    ),
    "button formaction elsewhere": WAGTAIL.replace(
        'type="submit"', 'type="submit" formaction="https://sso.test/"'
    ),
    "button for another form": WAGTAIL.replace(
        'type="submit"', 'type="submit" form="other"'
    )
    + '<form id="other" action="https://sso.test/" method="post"></form>',
}
PROBE = """
import json, sys
sys.path.insert(0, sys.argv[1])
from playwright.sync_api import sync_playwright
from e2e.tests.test_wagtail import wagtail_login_form

login, cases = sys.argv[2], json.loads(sys.argv[3])
results = {}


def serve(body):
    # Playwright passes the request as a second argument, so bind body here.
    return lambda route: route.fulfill(body=body, content_type="text/html")


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    for name, html in cases.items():
        page = browser.new_page()
        page.route("**/*", serve(html))
        page.goto(login)
        try:
            wagtail_login_form(page, login)
            results[name] = True
        except AssertionError:
            results[name] = False
        page.close()
    browser.close()
print(json.dumps(results))
"""


@unittest.skipUnless(find_spec("pytest_playwright"), "Install E2E browser dependencies")
class LoginGuardTests(unittest.TestCase):
    def test_only_a_post_to_the_login_url_receives_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    PROBE,
                    str(TEMPLATE),
                    LOGIN,
                    json.dumps(CASES),
                ],
                cwd=directory,
                env=browser_environment(dict(os.environ)),
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        accepted = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(
            accepted, {name: name == "wagtail" for name in CASES}, result.stderr
        )


if __name__ == "__main__":
    unittest.main()
