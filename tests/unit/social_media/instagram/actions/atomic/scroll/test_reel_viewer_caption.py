"""The caption of a Reel in the full-screen viewer is read whole before the account's post terms judge it.

Measured over 15 runs of an account with post terms: 207 posts were left out because the viewer
frames no post, so no caption was read there. On Instagram 410 the viewer shows the caption collapsed
on one line; one tap on it expands it in place (its whole text is then in its description), a second
tap collapses it again. On Instagram 447 the same tap opens the comments sheet over the Reel.

The screens are real captures, anonymized: a Reel of a Pixel 4a on Instagram 410 in French before and
after one tap on its caption (taken together, so the same words read the same in both), and the two
captures of Instagram 447 that `test_hashtag_reel_caption_sheet.py` documents.
"""

from types import SimpleNamespace

import pytest
from loguru import logger

import taktik.core.social_media.instagram.actions.atomic.scroll.post_reading as post_reading
from taktik.core.contract.shared import CAPTION, POST_CAPTION_UNREAD, POST_EXCLUDED_TERM
from taktik.core.shared.device.ui_dump import parse_ui_dump
from taktik.core.shared.filtering.excluded_terms import ExcludedTerms
from taktik.core.social_media.instagram.actions.atomic.scroll.post_reading import PostReadingMixin
from taktik.core.social_media.instagram.actions.base.base_business import term_exclusion
from taktik.core.social_media.instagram.actions.base.base_business.term_exclusion import post_verdict
from unit.paths import CORE

FIXTURES = CORE / "tests/unit/social_media/instagram/fixtures"
COLLAPSED = "ig410_fr_reel_viewer_caption_collapsed.xml"
EXPANDED = "ig410_fr_reel_viewer_caption_expanded.xml"
REEL_447 = "ig447_fr_reel_open.xml"
SHEET_447 = "ig447_fr_reel_caption_sheet.xml"


class _ViewerPhone:
    """A phone on a Reel: a tap inside the caption shows `after_tap`, a second one (or the back key)
    shows the Reel as it was."""

    def __init__(self, reel: str, after_tap: str):
        self.reel, self.after_tap = reel, after_tap
        self.shown = reel
        self.taps, self.backs = [], 0

    def snapshot(self, *_args, **_kwargs):
        return SimpleNamespace(root=parse_ui_dump((FIXTURES / self.shown).read_text(encoding="utf-8")))

    def click_coordinates(self, x, y):
        self.taps.append((x, y))
        self.shown = self.after_tap if self.shown == self.reel else self.reel
        return True

    def press_back(self):
        self.backs += 1
        self.shown = self.reel


class _Reader(PostReadingMixin):
    screen_height = 2340

    def __init__(self, phone):
        self.device = phone
        self.logger = logger


@pytest.fixture(autouse=True)
def _no_waits(monkeypatch):
    monkeypatch.setattr(post_reading.time, "sleep", lambda *_: None)


def _caption_bounds(name: str):
    reader = _Reader(_ViewerPhone(name, name))
    return reader._viewer_caption(reader._dump_root())["caption_bounds"]


def test_a_reel_caption_is_expanded_read_whole_and_collapsed_again():
    phone = _ViewerPhone(COLLAPSED, EXPANDED)

    context = _Reader(phone).read_framed_caption()

    assert context["caption_text"].rstrip().endswith("#name_102"), "the caption was not read down to its end"
    assert context["reframed"] is True and phone.shown == COLLAPSED, "the Reel was left with its caption open"
    left, top, right, bottom = _caption_bounds(COLLAPSED)
    x, y = phone.taps[0]
    assert left <= x <= right and top <= y <= bottom, "the first tap is not on the collapsed caption"
    assert len(phone.taps) == 2 and phone.backs == 0


def test_a_post_term_further_in_a_reel_caption_leaves_the_reel_out(monkeypatch):
    said = []
    monkeypatch.setattr(term_exclusion.IPCEmitter, "emit_term_exclusion", staticmethod(lambda *args: said.append(args)))
    host = SimpleNamespace(logger=logger, scroll_actions=_Reader(_ViewerPhone(COLLAPSED, EXPANDED)))

    verdict = term_exclusion.check_post_terms(host, author_hint="user_1", terms=ExcludedTerms(post_terms=("name_91",)))

    assert (verdict.reason, verdict.term, verdict.place) == (POST_EXCLUDED_TERM, "name_91", CAPTION)
    assert len(said) == 1
    assert verdict.identity is None, "the viewer frames no post of a list: the like there is the viewer's"


def test_a_reel_whose_caption_holds_no_term_may_be_liked():
    context = _Reader(_ViewerPhone(COLLAPSED, EXPANDED)).read_framed_caption()

    assert post_verdict(context, ExcludedTerms(post_terms=("zorvak",))).allowed


def test_a_tap_that_opens_the_comments_sheet_is_backed_out_of_and_the_reel_left_out():
    phone = _ViewerPhone(REEL_447, SHEET_447)

    context = _Reader(phone).read_framed_caption()

    assert phone.backs == 1 and phone.shown == REEL_447, "the sheet was left open over the Reel"
    assert len(phone.taps) == 1, "something was tapped in the sheet"
    verdict = post_verdict(context, ExcludedTerms(post_terms=("zorvak",)))
    assert verdict.reason == POST_CAPTION_UNREAD and verdict.unread == term_exclusion.UNREAD_STILL_TRUNCATED


def test_a_screen_that_is_neither_a_list_nor_a_viewer_reads_nothing():
    phone = _ViewerPhone(SHEET_447, SHEET_447)

    assert _Reader(phone).read_framed_caption() is None
    assert phone.taps == []
