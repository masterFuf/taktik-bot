"""The link of a post is the one "Copy link" has just copied, never the one copied before.

On a slow network Instagram puts the link in the clipboard several seconds after the tap. It was read
after one second: a collection on a hashtag filed its people under the link of another account's post,
copied an hour earlier. The clipboard cannot be emptied first, so an unchanged link is an unknown one.

The share sheet is a real capture (`ig410_en_share_sheet_over_sponsored_post.xml`).
"""

from types import SimpleNamespace

import pytest

from taktik.core.shared.device.ui_dump import parse_ui_dump
from taktik.core.social_media.instagram.workflows.common import post_navigation
from unit.paths import CORE

SHEET = CORE / "tests/unit/social_media/instagram/fixtures/ig410_en_share_sheet_over_sponsored_post.xml"
EARLIER = "https://www.instagram.com/p/AAAAAAAAAAA/"
THIS_POST = "https://www.instagram.com/p/BBBBBBBBBBB/"


class _Phone:
    """The open share sheet; "Copy link" fills the clipboard `copy_takes_s` after its tap."""

    def __init__(self, clock, held, copy_takes_s):
        self._clock, self._held, self._copy_takes_s = clock, held, copy_takes_s
        self._tree = parse_ui_dump(SHEET.read_text(encoding="utf-8"))
        self._tapped_at = None

    @property
    def clipboard(self):
        if self._tapped_at is not None and self._clock.seconds - self._tapped_at >= self._copy_takes_s:
            return THIS_POST
        return self._held

    def xpath(self, selector):
        nodes = self._tree.xpath(selector)
        return SimpleNamespace(exists=bool(nodes), click=self._tap, get_text=lambda: nodes[0].get("text"))

    def _tap(self):
        self._tapped_at = self._clock.seconds

    def press(self, _key):
        raise AssertionError("no system share picker here")


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(seconds=0.0)

    def sleep(seconds):
        now.seconds += seconds

    monkeypatch.setattr(post_navigation, "time", SimpleNamespace(monotonic=lambda: now.seconds, sleep=sleep))
    monkeypatch.setattr(post_navigation, "_close_share_sheet", lambda *_a: True)
    return now


def _link(phone):
    share_button = SimpleNamespace(click=lambda: None)
    extractors = SimpleNamespace(framed_post_element=lambda *_a, **_k: share_button)
    return post_navigation.get_post_url_from_share(phone, extractors=extractors)


@pytest.mark.parametrize("held", ["", "some other text", EARLIER])
@pytest.mark.parametrize("copy_takes_s", [0.0, 4.0])
def test_the_link_is_the_one_just_copied(clock, held, copy_takes_s):
    assert _link(_Phone(clock, held, copy_takes_s)) == THIS_POST


def test_a_link_that_never_comes_is_unknown(clock):
    assert _link(_Phone(clock, EARLIER, copy_takes_s=60.0)) is None
