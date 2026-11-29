import os
import shutil
import tempfile

import pytest


@pytest.fixture(scope="session", autouse=True)
def _isolated_scratch():
    from src.workspace import TEST_SCRATCH_ENV

    root = tempfile.mkdtemp(prefix="gaokao-pytest-")
    previous = os.environ.get(TEST_SCRATCH_ENV)
    os.environ[TEST_SCRATCH_ENV] = root
    try:
        yield root
    finally:
        if previous is None:
            del os.environ[TEST_SCRATCH_ENV]
        else:
            os.environ[TEST_SCRATCH_ENV] = previous
        shutil.rmtree(root, ignore_errors=True)
