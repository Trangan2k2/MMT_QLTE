import pytest
import app.main as app_main


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    app_main._hits.clear()
