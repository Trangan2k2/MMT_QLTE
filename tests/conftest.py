import os
import tempfile

_TEST_TMP = tempfile.mkdtemp(prefix="ogk_test_")
os.environ["OGK_DB"] = f"sqlite:///{_TEST_TMP}/pytest.db"
os.environ["OGK_DATA_KEY_FILE"] = f"{_TEST_TMP}/pytest_data.key"
os.environ["OGK_KEY"] = f"{_TEST_TMP}/pytest_ed25519.pem"

import pytest
import app.main as app_main


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    app_main._hits.clear()
