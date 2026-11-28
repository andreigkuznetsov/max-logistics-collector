"""Shared test configuration for using an existing Playwright browser cache."""

import os
from pathlib import Path

import pytest


@pytest.fixture(scope="session", autouse=True)
def configure_playwright_browsers():
    path = os.environ.get("MLC_TEST_PLAYWRIGHT_BROWSERS")
    if path is None:
        yield
        return

    browsers = Path(path).expanduser().resolve()
    if not path.strip() or not browsers.is_dir():
        raise pytest.UsageError(f"Playwright browser cache does not exist: {browsers}")

    with pytest.MonkeyPatch.context() as env:
        env.setenv("PLAYWRIGHT_BROWSERS_PATH", str(browsers))
        yield
