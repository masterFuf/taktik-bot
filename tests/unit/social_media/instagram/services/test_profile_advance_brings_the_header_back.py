"""After an advance in a profile's post list, a post left with its header above the top of the list
is brought back down until its header shows.

Measured on a Pixel 3a (Instagram 410 in French, 1080x2220) over the runs of 2026-12-10 and
2026-12-11: 16 of the 17 posts left out for "no post framed" came right after the advance. The
flick had stopped with the post's header just above the top of the list; the post, taller than
the list, filled it, so the next post's header was still under the bottom. No header on screen:
the landing did nothing, no post was framed, its caption could not be read and the post was left
out.

The screens are two real dumps of one scene, anonymized: a public profile's video with its header
just above the list, its button row on screen (`ig410_fr_profile_posts_header_above_list.xml`),
and the same list once pulled 302 px back down, the header under the top again
(`ig410_fr_profile_posts_header_pulled_back.xml`). `profile_posts_phone.py` replays them.
"""

import pytest

import taktik.core.shared.device.facade as shared_facade_module
import taktik.core.social_media.instagram.actions.atomic.scroll.feed_scroll as feed_scroll
import taktik.core.social_media.instagram.actions.atomic.scroll.post_reading as post_reading
import taktik.core.social_media.instagram.actions.base.device.facade as facade_module
from profile_posts_phone import PKG, ProfilePostsPhone, ReplayScroll, capture
from taktik.core.clone.device.proxy import CloneAwareDeviceProxy
from taktik.core.social_media.instagram.actions.base.device.facade import DeviceFacade
from taktik.core.social_media.instagram.ui.selectors.locales import set_active_locale

HEADER_ABOVE = capture("ig410_fr_profile_posts_header_above_list.xml")
PULLED_BACK = capture("ig410_fr_profile_posts_header_pulled_back.xml")
REEL_VIEWER = capture("ig410_en_reel_viewer.xml")
#: How far up the list sat in the first capture, from the second: what its button row travelled.
ABOVE_BY_PX = 302
PIXEL_3A_H = 2220
LIST_TOP = 231


@pytest.fixture(autouse=True)
def _french_phone():
    set_active_locale("fr")
    yield
    set_active_locale(None)


def _scroll_on(monkeypatch, phone):
    for module in (feed_scroll, post_reading, facade_module, shared_facade_module):
        monkeypatch.setattr(module.time, "sleep", phone.sleep)
    return ReplayScroll(phone, DeviceFacade(CloneAwareDeviceProxy(phone, PKG)))


def _phone_with_header_above(**kwargs):
    phone = ProfilePostsPhone(screen=PULLED_BACK, further=(HEADER_ABOVE, ABOVE_BY_PX),
                              height=PIXEL_3A_H, **kwargs)
    phone.offset = ABOVE_BY_PX
    return phone


def test_the_capture_frames_no_post(monkeypatch):
    scroll = _scroll_on(monkeypatch, _phone_with_header_above())

    assert scroll.framed_post_context() is None


def test_the_landing_pulls_the_post_down_until_its_header_shows(monkeypatch):
    phone = _phone_with_header_above()
    scroll = _scroll_on(monkeypatch, phone)

    landing = scroll.land_on_post_header()

    assert [(kind, direction) for kind, direction, _px in scroll.gestures] == [("swipe", "down")]
    context = scroll.framed_post_context()
    assert context is not None, "no post framed after the landing"
    assert context["header_desc"].startswith("user_2 a publié un(e) video")
    assert context["header_bounds"][1] >= LIST_TOP
    assert landing["framed"] is True
    assert landing["header_pulled_back"] is True


def test_the_pulls_stop_when_the_list_does_not_follow(monkeypatch):
    phone = _phone_with_header_above(obeys_back_swipes=False)
    scroll = _scroll_on(monkeypatch, phone)

    landing = scroll.land_on_post_header()

    assert [(kind, direction) for kind, direction, _px in scroll.gestures] == [("swipe", "down")] * 2
    assert landing["framed"] is False
    assert landing["header_pulled_back"] is False


def test_a_full_screen_reel_is_left_alone(monkeypatch):
    phone = ProfilePostsPhone(screen=REEL_VIEWER, height=PIXEL_3A_H)
    scroll = _scroll_on(monkeypatch, phone)

    landing = scroll.land_on_post_header()

    assert scroll.gestures == []
    assert landing["header_pulled_back"] is False
