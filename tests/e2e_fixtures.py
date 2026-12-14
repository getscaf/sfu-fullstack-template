"""Shared values for the E2E runner, launcher, preflight and evidence tests."""

from template.e2e.targets import Project

WORKLOADS = (
    "deployment/backend",
    "statefulset/postgres",
    "deployment/mailhog",
    "deployment/redis",
    "deployment/frontend",
)
PROJECT = Project("kind-cms-demo", "default", True, True, False, WORKLOADS)
# A synthetic credential that repr() and JSON both escape.
ESCAPED_SECRET = "back\\slash'quote\"double"
