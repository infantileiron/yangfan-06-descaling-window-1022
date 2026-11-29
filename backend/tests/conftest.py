import os

DATABASE = "/tmp/ql-additions-tests.db"
if os.path.exists(DATABASE):
    os.remove(DATABASE)
os.environ.setdefault("DATABASE_URL", f"sqlite:///{DATABASE}")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6399/0")
os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("ARTIFACTS_DIR", "/tmp/ql-additions-artifacts")
os.environ.setdefault("SEED_DEMO", "false")
os.makedirs(os.environ["ARTIFACTS_DIR"], exist_ok=True)

import pytest  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402


@pytest.fixture(autouse=True)
def retry_sqlite_locks(monkeypatch):
    """SQLite serializes writers; a concurrent test can hit a transient lock instead of exercising
    our row-lock logic. Retry those so the test asserts quota behaviour, not SQLite quirks."""
    import src.services.additions as service

    original = service.confirm

    def wrapped(run_id, body, actor):
        for attempt in range(5):
            try:
                return original(run_id, body, actor)
            except OperationalError as exc:
                if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                    raise
                if attempt == 4:
                    raise
                import time; time.sleep(0.05 * (attempt + 1))
        return None

    monkeypatch.setattr(service, "confirm", wrapped)
    yield
