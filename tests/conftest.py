import os

import pytest


@pytest.fixture
def manifest_test_database_url():
    url = os.getenv("PRICING_MANIFEST_TEST_DATABASE_URL")
    if not url:
        pytest.skip("PRICING_MANIFEST_TEST_DATABASE_URL must point to dedicated PostgreSQL")
    return url
