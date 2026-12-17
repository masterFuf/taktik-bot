"""The like and comment counts read on a list of posts are the framed post's, each told by its icon.

Two faults gave wrong numbers. The counts were taken from the description of the FIRST media of the
screen, often the post above's or the next one's: 96 400 likes for a post that has 404 518. Without
such a description they were the two largest numbers of the button row, which also counts the reposts
and the shares: 6 585 comments (the shares) for a post that has 482, and the comments taken for the
likes of a post that hides its likes.

The screens are real anonymized dumps; the host is the production one (`BaseBusinessAction`, whose
extractors the like, the feed, the hashtag and the Lab's `post.read_stats` use), on a phone that
replays the capture.
"""

import re

import pytest

from profile_posts_phone import PKG, ProfilePostsPhone, capture
from taktik.core.clone.device.proxy import CloneAwareDeviceProxy
from taktik.core.social_media.instagram.actions.base.base_business import BaseBusinessAction
from taktik.core.social_media.instagram.actions.base.device.facade import DeviceFacade


def _extractors(name):
    screen = capture(name)
    height = max(int(bottom) for bottom in re.findall(r'bounds="\[\d+,\d+\]\[\d+,(\d+)\]"', screen))
    phone = ProfilePostsPhone(screen=screen, height=height)
    return phone, BaseBusinessAction(DeviceFacade(CloneAwareDeviceProxy(phone, PKG))).ui_extractors


#: (capture, likes, comments); None: the screen does not show that count.
FRAMED_POST_COUNTS = [
    # The row counts the reposts and the shares too.
    ("ig410_en_comment_sheet.xml", 76800, 482),
    ("ig410_en_profile_posts_video_row_shown.xml", 45800, 594),
    ("ig410_fr_feed_collaboration_framed.xml", 832, 294),
    ("ig410_fr_feed_post_without_header.xml", 19300, 230),
    # No number after the bubble: no comment, whatever the reposts and the shares count.
    ("ig410_en_feed_suggested_post_no_comment.xml", 44, 0),
    ("ig410_fr_feed_framed_header_without_its_name.xml", 24, 0),
    ("ig410_fr_feed_two_captions.xml", 58, 0),
    # Likes hidden: the first number of the row is the comment count.
    ("ig410_fr_home_feed_framed_post_hides_likes.xml", None, 11),
    # Another post's media or row on the same screen.
    ("ig410_fr_home_feed_likes_above_framed_post.xml", 743, 5),
    ("ig410_en_controlled_scroll_feed_two_rows_after.xml", 184000, 1300),
    ("ig447_fr_home_feed_hidden_likes_above_framed_post.xml", 9, 1),
    ("ig447_fr_profile_posts_next_header_mid_screen.xml", 404518, 1141),
    ("ig447_fr_profile_posts_list.xml", 1781, 38),
    ("ig447_fr_profile_post_collab_carousel_action_row.xml", 63570, 3483),
    # The framed post's row under the bottom: its media says it, never the row above.
    ("ig447_fr_profile_posts_row_below_screen.xml", 333501, 797),
    ("ig410_en_controlled_scroll_feed_after.xml", 303, 6),
    # No row at all, under an open comment sheet.
    ("ig410_en_comment_sheet_expanded_keyboard_c57s.xml", 8820, 2863),
    # Counts past a thousand: the whole number, not its last group.
    ("ig410_en_comment_sheet_litho_bodies.xml", 11100590, 46400),
    ("ig410_fr_feed_heart_of_post_above_at_top.xml", 6151, 6),
    ("ig447_fr_post_opened_from_search_profile.xml", 14194, 189),
    ("ig410_en_controlled_scroll_profile_posts_after.xml", 666060, 1898),
    # A description that says "0 likes" over a row that counts some.
    ("ig447_fr_home_feed_share_row_cut_by_tab_bar.xml", 13, 1),
    ("ig410_en_controlled_scroll_feed_two_rows_before.xml", 25, 0),
]


@pytest.mark.parametrize("name,likes,comments", FRAMED_POST_COUNTS)
def test_the_counts_are_the_framed_posts(name, likes, comments):
    _phone, extractors = _extractors(name)

    assert extractors.extract_post_stats_atomic() == {"likes": likes, "comments": comments}
    assert extractors.extract_likes_count_from_ui(is_reel=False) == (likes or 0)
    assert extractors.extract_comments_count_from_ui(is_reel=False) == comments


def test_the_row_above_says_nothing_of_a_post_whose_own_counts_are_off_screen():
    _phone, extractors = _extractors("ig410_en_feed_carousel_framed.xml")

    assert extractors.extract_post_stats_atomic() is None


def test_reading_the_counts_moves_nothing():
    phone, extractors = _extractors("ig447_fr_profile_posts_row_below_screen.xml")

    extractors.extract_post_stats_atomic()

    assert phone.taps == [] and phone.offset == 0


@pytest.mark.parametrize("name,likes,comments", [
    ("ig410_en_reel_viewer.xml", 648, 23),
    ("ig410_fr_reel_viewer.xml", 4215, 73),
    ("ig447_fr_reel_open.xml", 6394, 21),
])
def test_the_reel_viewer_keeps_its_own_counters(name, likes, comments):
    _phone, extractors = _extractors(name)

    assert extractors.extract_likes_count_from_ui(is_reel=True) == likes
    assert extractors.extract_comments_count_from_ui(is_reel=True) == comments
