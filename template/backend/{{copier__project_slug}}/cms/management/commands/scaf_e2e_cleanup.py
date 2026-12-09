from ...e2e_fixtures import FixtureCommand, cleanup


class Command(FixtureCommand):
    help = "Remove the local Wagtail fixture owned by a browser E2E run."

    def handle(self, *, run_key, email, **options):
        cleanup(run_key, email)
