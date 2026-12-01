import os

import pytest

# Tests must never write to a real Langfuse project. Set before .env is loaded, which keeps these.
os.environ["LANGFUSE_PUBLIC_KEY"] = ""
os.environ["LANGFUSE_SECRET_KEY"] = ""

from ferry import datagen, tracing  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def datasets():
    """Make sure the test data exists and matches the generator."""
    for name in datagen.LAYOUTS:
        datagen.build(name)


@pytest.fixture(autouse=True)
def no_remote_traces():
    assert tracing.langfuse_client() is None
