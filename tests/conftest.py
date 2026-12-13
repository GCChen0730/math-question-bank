import inspect
import os
import sys
import tempfile
from pathlib import Path

import pytest

# The project reads UTF-8 sources and fixtures by contract. Windows defaults to
# the ANSI code page, so re-execute pytest in UTF-8 mode once before test modules
# import and read files. PYTHONUTF8=1 from the caller skips this branch.
if (os.name == "nt" and not sys.flags.utf8_mode
        and os.environ.get("MATHBANK_TEST_UTF8_REEXEC") != "1"):
    import subprocess
    environment = os.environ.copy()
    environment["PYTHONUTF8"] = "1"
    environment["MATHBANK_TEST_UTF8_REEXEC"] = "1"
    raise SystemExit(subprocess.call(
        [sys.executable, "-X", "utf8", "-m", "pytest", *sys.argv[1:]],
        env=environment,
    ))

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker
from mathbank import database
from mathbank.database import Base, Question

# Configure database module to use in-memory SQLite with StaticPool for tests
test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)
TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

# Patch the database module's engine and SessionLocal
database.engine = test_engine
database.SessionLocal = TestSessionLocal


@pytest.fixture(scope="session", autouse=True)
def dispose_test_engine_after_session():
    yield
    test_engine.dispose()


# Patch sync_helper output paths globally during testing to avoid overwriting or clearing real data_backup files
from mathbank import sync_helper
import tempfile
import os
test_backup_dir = tempfile.mkdtemp()
sync_helper.BACKUP_DIR = test_backup_dir
sync_helper.JSON_BACKUP_PATH = os.path.join(test_backup_dir, "questions_backup.json")
sync_helper.MD_BACKUP_PATH = os.path.join(test_backup_dir, "questions_library.md")

@pytest.fixture(scope="function")
def db_session():
    # Create all tables in the in-memory database
    Base.metadata.create_all(bind=test_engine)
    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=test_engine)

def _symlinks_available() -> bool:
    if os.name != "nt":
        return True
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "target"
        target.mkdir()
        try:
            (Path(tmp) / "link").symlink_to(target, target_is_directory=True)
            return True
        except OSError:
            return False


SYMLINKS_AVAILABLE = _symlinks_available()


def pytest_collection_modifyitems(config, items):
    """Skip symlink-dependent cases when Windows lacks the privilege."""
    if SYMLINKS_AVAILABLE:
        return
    skip = pytest.mark.skip(reason="Windows symlink privilege is unavailable")
    for item in items:
        try:
            source = inspect.getsource(item.function)
        except (OSError, TypeError):
            source = ""
        name = item.name.lower()
        if ("symlink" in name or "symlinked" in name
                or "symlink_to(" in source or "os.symlink(" in source):
            item.add_marker(skip)


@pytest.fixture(scope="function")
def client(db_session):
    from fastapi.testclient import TestClient
    from main import app
    from mathbank.database import get_db

    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
