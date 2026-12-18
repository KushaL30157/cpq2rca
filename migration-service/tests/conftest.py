"""Test-wide guards.

AUTOMATION_CONTROL_ENABLED is forced off for every test, whatever migration-service/.env says. On 2026-12-17 the
suite ran while .env had the switch on (for a demo): test_mapping_apply's run_batch then opened a REAL automation
window in cpq2rca (AS-00020, holder "B") and switched org automation off until it was restored by hand. A test that
needs the switch on patches it itself (for example app.automation.batch._enabled or app.api.automation.enabled).
An environment variable takes precedence over .env in pydantic-settings.
"""
import os

os.environ["AUTOMATION_CONTROL_ENABLED"] = "false"

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()
assert get_settings().automation_control_enabled is False, "tests must never switch org automation off"
