"""A post already scraped is recognised whatever copy of its link is given.

Instagram adds a token of its own to every copied link, and the check compared whole links: a post
scraped twice was never known the second time.
"""

import sqlite3

import pytest

from taktik.core.database.local.schema import create_schema
from taktik.core.database.repositories.instagram.scraping.scraped_profile_repository import ScrapedProfileRepository

POST = "https://www.instagram.com/p/Ab_dEf12345/"
FIRST_COPY = POST + "?igsh=AAAA1111"
SECOND_COPY = POST + "?avpt=BBBB2222"


@pytest.fixture
def repository():
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    yield ScrapedProfileRepository(conn)
    conn.close()


def _links(repository):
    return [row[0] for row in repository._conn.execute("SELECT source_post_url FROM scraped_profiles")]


def test_the_link_is_kept_without_the_token_of_its_copy(repository):
    assert repository.link_profile_to_session(1, 10, FIRST_COPY)

    assert _links(repository) == [POST]


def test_another_copy_of_the_link_is_the_same_post(repository):
    repository.link_profile_to_session(1, 10, FIRST_COPY)

    assert repository.is_post_url_already_scraped(SECOND_COPY)


def test_a_row_kept_with_its_token_still_tells_the_post(repository):
    repository._conn.execute(
        "INSERT INTO scraped_profiles (platform, scraping_id, profile_id, source_post_url)"
        " VALUES ('instagram', 1, 10, ?)", (FIRST_COPY,))

    assert repository.is_post_url_already_scraped(SECOND_COPY)


@pytest.mark.parametrize("other", ["https://www.instagram.com/p/AbXdEf12345/", "https://www.instagram.com/p/b_dEf12345/", "", None])
def test_another_post_is_not_known(repository, other):
    repository.link_profile_to_session(1, 10, FIRST_COPY)

    assert not repository.is_post_url_already_scraped(other)
