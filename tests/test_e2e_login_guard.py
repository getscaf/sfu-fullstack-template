"""Check the Wagtail sign-in guard against how real Chromium submits forms."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
    # Neither control submits the form, so a click would send nothing.
    "button that does not submit": WAGTAIL.replace('type="submit"', 'type="button"'),
    "disabled button": WAGTAIL.replace('type="submit"', 'type="submit" disabled'),
    "button in a disabled fieldset": WAGTAIL.replace(
        "<button", "<fieldset disabled><button"
    ).replace("</button>", "</button></fieldset>"),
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

SIGN_IN_PROBE = """
import json, sys
sys.path.insert(0, sys.argv[1])
from playwright.sync_api import sync_playwright
from e2e.tests.test_wagtail import sign_in

login, html = sys.argv[2], sys.argv[3]
with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page()
    page.route(login, lambda route: route.fulfill(body=html, content_type="text/html")
               if route.request.method == "GET" else route.fallback())
    page.goto(login)
    try:
        sign_in(page, login, "synthetic-editor", "synthetic-password")
        accepted = True
    except AssertionError:
        accepted = False
    browser.close()
print(json.dumps(accepted))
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

    def test_sign_in_never_replays_credentials_through_a_redirect(self):
        # 307 and 308 keep the POST body, so the credentials would reach the
        # redirect target. Wagtail's own 302 becomes a GET and is allowed.
        hits = []

        class Server(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body=b"", headers=()):
                self.send_response(status)
                for name, value in headers:
                    self.send_header(name, value)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                hits.append(("GET", self.path))
                page = WAGTAIL if self.path.startswith("/cms/login/") else "<p>admin</p>"
                self.reply(200, page.encode())

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                hits.append(("POST", self.path, self.rfile.read(length).decode()))
                if self.path.startswith("/cms/login/"):
                    status = int(self.path.rsplit("=", 1)[1])
                    self.reply(status, headers=[("Location", "/collect/")])
                else:
                    self.reply(200, b"<p>collected</p>")

        server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            results = {}
            for status in (302, 307, 308):
                hits.clear()
                login = f"{base}/cms/login/"
                # The form posts back to its own URL, which carries the status.
                page = WAGTAIL.replace('action="/cms/login/"', f'action="/cms/login/?status={status}"')
                result = self.run_probe(SIGN_IN_PROBE, f"{login}?status={status}", page)
                results[status] = (
                    json.loads(result.stdout.strip().splitlines()[-1]),
                    [hit for hit in hits if hit[1] == "/collect/"],
                )
        finally:
            server.shutdown()
        self.assertEqual(results[302][0], True)
        self.assertEqual(results[302][1], [("GET", "/collect/")])
        for status in (307, 308):
            with self.subTest(status=status):
                self.assertEqual(results[status][0], False)
                self.assertEqual(results[status][1], [])

    def run_probe(self, probe, login, page):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-c", probe, str(TEMPLATE), login, page],
                cwd=directory,
                env=browser_environment(dict(os.environ)),
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result


if __name__ == "__main__":
    unittest.main()
