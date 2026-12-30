import pytest

from config import Settings


def test_reads_the_environment_with_its_type(monkeypatch):
    monkeypatch.setenv("WORKERS", "5")
    monkeypatch.setenv("NOTIFY_TIMEOUT_SECONDS", "1.5")

    settings = Settings.from_env()

    assert (settings.workers, settings.notify_timeout_seconds) == (5, 1.5)


def test_rejects_a_heartbeat_slower_than_the_abandon_time():
    with pytest.raises(ValueError):
        Settings(heartbeat_seconds=30, abandoned_after_seconds=20)
