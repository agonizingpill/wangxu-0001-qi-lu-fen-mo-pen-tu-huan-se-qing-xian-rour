import os

import psycopg
import pytest
from psycopg.rows import dict_row


@pytest.fixture(scope="session")
def dsn():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("SELECT 1")
    return url


@pytest.fixture()
def conn(dsn):
    connection = psycopg.connect(dsn, row_factory=dict_row, autocommit=False)
    yield connection
    connection.rollback()
    connection.close()


@pytest.fixture()
def committed(dsn):
    """A second connection used to observe committed state across transactions."""
    connection = psycopg.connect(dsn, row_factory=dict_row, autocommit=False)
    yield connection
    connection.rollback()
    connection.close()


@pytest.fixture()
def observer(dsn):
    """A third connection that never participates in the race."""
    connection = psycopg.connect(dsn, row_factory=dict_row, autocommit=True)
    yield connection
    connection.close()


@pytest.fixture()
def clean(dsn):
    with psycopg.connect(dsn, row_factory=dict_row) as connection:
        connection.execute("TRUNCATE TABLE screening_invalidations, screening_furnace_checks, "
                           "screening_runs, first_article_releases, held_articles, contamination_screens, "
                           "check_coupons, powder_isolations, color_changeovers, jobs, pigment_history, "
                           "furnace_lots, coating_lines, audit_events RESTART IDENTITY CASCADE")
        connection.commit()
    yield
