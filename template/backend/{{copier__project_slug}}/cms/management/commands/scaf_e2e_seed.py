import json
import sys

from ...e2e_fixtures import FixtureCommand, seed


class Command(FixtureCommand):
    help = "Seed the local Wagtail fixture owned by a browser E2E run."

    def handle(self, *, run_key, email, **options):
        password = sys.stdin.readline().rstrip("\n")
        self.stdout.write(json.dumps(seed(run_key, email, password)))
