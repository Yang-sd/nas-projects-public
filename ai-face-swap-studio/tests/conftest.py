import os
import shutil
import tempfile
from pathlib import Path

import pytest

TEST_ROOT = Path(tempfile.mkdtemp(prefix="face-swap-tests-"))
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_ROOT / 'app.db'}"
os.environ["STORAGE_ROOT"] = str(TEST_ROOT / "storage")


@pytest.fixture(autouse=True)
def isolate_test_state():
    from backend.app.database import Base, engine

    Base.metadata.drop_all(bind=engine)
    shutil.rmtree(TEST_ROOT / "storage", ignore_errors=True)
    yield
