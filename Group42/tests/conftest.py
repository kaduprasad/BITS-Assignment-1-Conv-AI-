from datetime import date

import pytest

from pollinator_assistant.config import get_settings
from pollinator_assistant.services import build_services

TODAY = date(2026, 12, 10)
ALLOWED_STATUSES = {"SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"}


@pytest.fixture
def settings(tmp_path):
    return get_settings(db_path=tmp_path / "test.db", export_dir=tmp_path / "exports")


@pytest.fixture
def services(settings):
    return build_services(settings, today=lambda: TODAY)


@pytest.fixture
def chat(services):
    """chat(session, *messages) -> list of TurnResult."""
    def _chat(session, *messages):
        return [services.manager.handle(session, m) for m in messages]
    return _chat
