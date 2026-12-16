"""Closing the likers or the comments sheet of a post leaves that post on screen.

An open Reel spells its like count « Nombre de J’aime » in French, and « J’aime » anywhere on screen
was the proof of an open likers sheet: once the sheet was closed, a second Back left the Reel. The
commenters were then looked for on the grid, the next Back left the hashtag, and the collection
ended after one post.

The screens are real captures (Instagram 410 and 447 in French); Back walks from one to the next.
"""

import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from loguru import logger

from unit.social_media.instagram.services.profile_posts_phone import capture
from taktik.core.shared.device.ui_dump import parse_ui_dump
from taktik.core.social_media.instagram.ui.selectors.locales import set_active_locale
from taktik.core.social_media.instagram.workflows.common.detection import is_likers_popup_open
from taktik.core.social_media.instagram.workflows.scraping.scraping_workflow import ScrapingWorkflow

REELS = ["ig410_fr_reel_viewer.xml", "ig410_fr_reel_viewer_caption_collapsed.xml",
         "ig410_fr_reel_viewer_caption_expanded.xml", "ig410_fr_reel_viewer_paused.xml",
         "ig447_fr_reel_open.xml"]
LIKERS_SHEETS = ["ig410_fr_likers_sheet.xml", "ig447_fr_likers_sheet_over_post_after_search.xml"]
COMMENT_SHEETS = ["ig410_fr_comment_sheet.xml", "ig447_fr_comment_sheet.xml"]
BEHIND_THE_POST = "ig410_fr_home_feed_reel_row.xml"


class _PhoneWithBack:
    """The captures in the order Back shows them."""

    def __init__(self, *screens):
        self.screens = list(screens)

    def xpath(self, selector):
        return SimpleNamespace(exists=bool(parse_ui_dump(capture(self.screens[0])).xpath(selector)))

    def press(self, key):
        assert key == "back"
        self.screens.pop(0)


@pytest.fixture(autouse=True)
def _french_phone_no_waits(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *_: None)
    set_active_locale("fr")
    yield
    set_active_locale(None)


def _scraping_on(phone):
    workflow = object.__new__(ScrapingWorkflow)
    workflow.device = phone
    workflow.logger = logger
    workflow.config = {}
    # The rows are not read here: the list's own tools are never called.
    workflow.detection_actions = Mock()
    workflow.scroll_actions = Mock()
    workflow._open_likers_list = lambda: True
    workflow._scrape_list = lambda **_kw: [{"username": "name_1"}]
    workflow.ui_extractors = SimpleNamespace(
        framed_post_element=lambda *_a, **_kw: SimpleNamespace(click=lambda: None))
    return workflow


def _likers(workflow):
    return workflow._scrape_likers_of_open_post(5, "HASHTAG_LIKER", "tag", None)


def _commenters(workflow):
    return workflow._scrape_post_commenters(max_count=5, source_name="tag")


@pytest.mark.parametrize("reel", REELS)
def test_an_open_reel_is_not_a_likers_sheet(reel):
    assert not is_likers_popup_open(_PhoneWithBack(reel))


@pytest.mark.parametrize("sheet", LIKERS_SHEETS)
def test_a_likers_sheet_is_still_recognised(sheet):
    assert is_likers_popup_open(_PhoneWithBack(sheet))


@pytest.mark.parametrize("reel", REELS)
@pytest.mark.parametrize("read, sheet", [(_likers, s) for s in LIKERS_SHEETS] + [(_commenters, s) for s in COMMENT_SHEETS])
@pytest.mark.parametrize("backs", [1, 2], ids=["folded", "expanded"])
def test_the_reel_is_on_screen_once_its_sheet_is_read(reel, read, sheet, backs):
    phone = _PhoneWithBack(*[sheet] * backs, reel, BEHIND_THE_POST)

    assert read(_scraping_on(phone)) == [{"username": "name_1"}]

    assert phone.screens[0] == reel


@pytest.mark.parametrize("read", [_likers, _commenters])
def test_no_back_is_pressed_when_the_sheet_is_already_gone(read):
    phone = _PhoneWithBack(REELS[0], BEHIND_THE_POST)

    read(_scraping_on(phone))

    assert phone.screens[0] == REELS[0]
