"""Opening a hashtag: tapping its row in the results, never the search field that holds the query.

The query is written in the search field, so the field carries the hashtag's text too. Asked
before the results were drawn, "any element holding #tag" answered with the field: the tap landed
on it, the same text then "confirmed" the page, and a scraping of the search screen ended
COMPLETED with nothing to collect.

The screens are real captures, anonymized: on a hashtag page the field is the only element that
carries the hashtag's text, which is also what the search screen shows before its results.
"""

import types

import pytest

from taktik.core.shared.device.ui_dump import parse_ui_dump
from taktik.core.social_media.instagram.actions.atomic.navigation.search_navigation import (
    SearchNavigationMixin,
)
from taktik.core.social_media.instagram.ui.selectors.shell.navigation import NAVIGATION_SELECTORS
from taktik.core.social_media.instagram.ui.selectors.shell.screen_state import (
    DETECTION_SELECTORS,
)
from taktik.core.social_media.instagram.ui.selectors.surfaces.content_creation import (
    CONTENT_CREATION_SELECTORS,
)
from unit.paths import CORE

FIXTURES = CORE / "tests/unit/social_media/instagram/fixtures"
SEARCH_FIELD = '//*[contains(@resource-id, "action_bar_search_edit_text")]'
RESULTS = "ig410_fr_hashtag_search_results.xml"
PAGES = ["ig410_fr_hashtag_page.xml", "ig410_en_hashtag_page.xml", "ig447_fr_hashtag_page.xml"]
CATALOGS = pytest.mark.parametrize(
    "catalog", [NAVIGATION_SELECTORS, CONTENT_CREATION_SELECTORS], ids=["navigation", "content"])


def _screen(name):
    return parse_ui_dump((FIXTURES / name).read_text(encoding="utf-8"))


def _typed_hashtag(root):
    return root.xpath(SEARCH_FIELD)[0].get("text").lstrip("#")


@CATALOGS
@pytest.mark.parametrize("name", PAGES + [RESULTS])
def test_no_result_selector_answers_on_the_search_field(catalog, name):
    root = _screen(name)
    field = root.xpath(SEARCH_FIELD)[0]

    for selector in catalog.hashtag_result_selectors(_typed_hashtag(root)):
        assert field not in root.xpath(selector), selector


@CATALOGS
def test_the_first_answer_is_the_row_of_the_hashtag(catalog):
    root = _screen(RESULTS)
    hashtag = _typed_hashtag(root)

    found = [root.xpath(selector) for selector in catalog.hashtag_result_selectors(hashtag)]

    assert next(nodes for nodes in found if nodes)[0].get("text") == f"#{hashtag}"


class _Quiet:
    def __getattr__(self, _name):
        return lambda *_a, **_k: None


def _navigation(root):
    """The production navigation, its taps answered yes, on a phone that shows `root` after them."""
    nav = SearchNavigationMixin.__new__(SearchNavigationMixin)
    nav.logger = _Quiet()
    nav.detection_selectors = DETECTION_SELECTORS
    nav.device = types.SimpleNamespace(
        xpath=lambda selector: types.SimpleNamespace(exists=bool(root.xpath(selector))))
    nav.navigate_to_search = lambda: True
    nav._ensure_taktik_keyboard = lambda: None
    nav._human_like_delay = lambda *_a, **_k: None
    nav._type_text_checked = lambda _text: True
    nav._find_and_click = lambda *_a, **_k: True
    nav._wait_for_element = lambda selectors, **_k: any(root.xpath(s) for s in selectors)
    return nav


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    import taktik.core.social_media.instagram.actions.atomic.navigation.search_navigation as module

    monkeypatch.setattr(module.time, "sleep", lambda *_: None)


@pytest.mark.parametrize("name", PAGES)
def test_a_hashtag_page_is_reached(name):
    root = _screen(name)

    assert _navigation(root).navigate_to_hashtag(_typed_hashtag(root)) is True


def test_still_on_the_search_screen_is_not_reached():
    root = _screen(RESULTS)

    assert _navigation(root).navigate_to_hashtag(_typed_hashtag(root)) is False
