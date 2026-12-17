"""Scraping-flow actions for Instagram compat diagnostics (Cartography Lab).

The reads/navigations at the heart of every follower/following/post scrape, exposed so each
can be unit-tested in isolation (a selector drift here silently yields 0 profiles in prod):
- entry navigations (``a.nav``): open a hashtag / open a post by URL (deep-link).
- list reads/detections (``a.detection``): list the visible profiles, a row's follow state,
  open a row's profile, and the three stop signals (limited list, end reached, suggestions
  section).
- list pagination (``a.scroll``): scroll the followers list, click "load more".
- shared helpers: read a post's share URL, detect reel-vs-post.

All call the exact production methods on the warm Lab device. Only usernames/flags are
returned (never raw UI element objects).
"""

from loguru import logger

from bridges.tools.lab.actions.instagram import action, detection_action
from bridges.tools.lab.action_test.not_applicable import absent_on_screen


# === Entry navigations =======================================================

@action("navigation.open_hashtag")
def open_hashtag(a, p):
    """Navigate to a hashtag page (search + open result) — the entry of a hashtag scrape.
    Param: hashtag (required, with or without #)."""
    hashtag = (p.get("hashtag") or "").strip().lstrip("#")
    if not hashtag:
        return {"success": False, "message": "hashtag param is required"}
    ok = a.nav.navigate_to_hashtag(hashtag)
    return {"success": bool(ok), "message": f"#{hashtag} open={ok}"}


@action("navigation.open_post_url")
def open_post_url(a, p):
    """Open a post by its URL via deep-link (fragile cross-device) — the entry of a
    post_url scrape. Param: post_url (required)."""
    post_url = (p.get("post_url") or "").strip()
    if not post_url:
        return {"success": False, "message": "post_url param is required"}
    ok = a.nav.navigate_to_post_url(post_url)
    return {"success": bool(ok), "message": f"post url open={ok}"}


@action("post_url.read_post_author")
def read_post_author(a, p):
    """Read the author of the open post the way the post URL workflow does
    (`PostUrlBusiness._extract_author_username`: media label, profile picture, header, text). On a
    post in collaboration the header names several accounts ("a et b", "a and 2 others"): the
    read must return the first handle, never the line. No gesture."""
    from taktik.core.social_media.instagram.workflows.automation.post_url.workflow import PostUrlBusiness

    author = PostUrlBusiness(a.device)._extract_author_username()
    if not author:
        return {"success": False, "message": "post author unreadable", "details": {"author": None}}
    return {"success": True, "message": f"@{author}", "details": {"author": author}}


# === List reads / stop signals ===============================================

@action("scraping.list_visible_profiles")
def list_visible_profiles(a, p):
    """Read the profiles currently visible in a followers/following list (the core scrape
    read — a selector drift yields 0 silently). Returns usernames + count (no raw elements).
    Be on a followers/following list."""
    rows = a.detection.get_visible_followers_with_elements() or []
    usernames = [r.get("username") for r in rows if isinstance(r, dict) and r.get("username")]
    logger.info(f"scraping.list_visible_profiles: {len(usernames)} visible profile(s)")
    return {"success": bool(usernames), "count": len(usernames),
            "usernames": usernames[:80], "message": f"{len(usernames)} visible profile(s)"}


@action("scraping.read_reactions")
def read_reactions(a, p):
    """Read who liked or commented the open post, as a collection tells it (`PostReactions` on the
    strategy of the sheet on screen): the comments with the length of their text (the Lab keeps its
    results in a journal, a third party's words do not go there), the likers without. One reading of
    the rows on screen, no gesture. Be on the open likers or comments sheet of a post; param post_author
    (optional): left out, as the post's author is in a run."""
    from types import SimpleNamespace

    from taktik.core.contract.shared import REACTION_COMMENT, REACTION_LIKE
    from taktik.core.social_media.instagram.workflows.common.detection import (
        is_comments_view_open,
        is_likers_popup_open,
    )
    from taktik.core.social_media.instagram.workflows.scraping.list_strategy import (
        make_commenters_strategy,
        make_likers_strategy,
    )
    from taktik.core.social_media.instagram.workflows.scraping.reactions import PostReactions

    host = SimpleNamespace(device=a.device, logger=logger, detection_actions=a.detection, scroll_actions=a.scroll)
    # The comments first: their sheet is a bottom sheet too, which is what tells a likers sheet.
    if is_comments_view_open(a.device, logger):
        strategy, kind = make_commenters_strategy(host), REACTION_COMMENT
    elif is_likers_popup_open(a.device, logger):
        strategy, kind = make_likers_strategy(host), REACTION_LIKE
    else:
        return {"success": False, "message": "no likers or comments sheet is open"}

    told = []
    reactions = PostReactions(
        kind, "", (p.get("post_author") or "").strip().lstrip("@") or None, strategy.read_texts,
        emit=lambda username, kind, text, **_post: told.append(
            {"username": username, "kind": kind, "text_length": len(text) if text else None}))
    reactions.hear([row.get("username") for row in strategy.get_visible() or []], new_screen=True)
    reactions.close()
    unread = sum(1 for line in told if line["kind"] == "comment" and not line["text_length"])
    return {"success": bool(told),
            "message": f"{len(told)} {kind}(s)" + (f", {unread} without a readable text" if unread else ""),
            "details": {"count": len(told), "kind": kind, "unread_texts": unread, "reactions": told}}


@action("scraping.crop_row_avatars")
def crop_row_avatars(a, p):
    """Crop the picture of each visible row of a followers/following list or a likers sheet, as the
    scrape without visits does (production `get_visible_followers_with_elements`, then
    `ReadingAvatars`: one screenshot for the screen). Returns, per username, whether a picture was
    cropped and its size, never the image. Be on such a list."""
    from taktik.core.social_media.instagram.workflows.scraping.list_scraping import ReadingAvatars

    rows = [r for r in (a.detection.get_visible_followers_with_elements() or []) if r.get("username")]
    # The raw device under the facade, as the scraping workflow holds it.
    avatars = ReadingAvatars(a.device._device, logger)
    sizes = {}
    for row in rows:
        picture = avatars.picture_of(row)
        sizes[row["username"]] = len(picture) * 3 // 4 // 1024 if picture else None
    cropped = [name for name, size in sizes.items() if size is not None]
    return {"success": bool(cropped), "count": len(cropped), "rows": len(rows),
            "details": {"size_kb_by_username": sizes},
            "message": f"{len(cropped)}/{len(rows)} row picture(s) cropped"}


@action("scraping.get_row_follow_state")
def get_row_follow_state(a, p):
    """Read the relationship shown by a follower ROW's action button WITHOUT opening the profile:
    follow (none) / follow_back (they follow us) / following (we follow them) / requested / unknown.
    Lets a workflow skip an already-related follower straight from the list. Param: username.
    Be on a followers/following list. Same production read the acquisition workflow uses."""
    username = (p.get("username") or "").strip().lstrip("@")
    if not username:
        return {"success": False, "message": "username param required"}
    state = a.detection.get_row_follow_state(username)
    logger.info(f"scraping.get_row_follow_state @{username}: {state}")
    return {"success": state != "unknown", "message": state,
            "details": {"username": username, "follow_state": state}}


@action("scraping.open_row_profile")
def open_row_profile(a, p):
    """Open the profile of a list row, as the Target, likers and hashtag loops do: the production
    `click_follower_in_list`, which finds the username on one photo of the screen and taps a
    human point inside its bounds. Param: username. Be on a followers/following or likers list."""
    username = a.detection._clean_username(p.get("username") or "")
    if not username:
        return {"success": False, "message": "username param required"}
    opened = a.detection.click_follower_in_list(username)
    logger.info(f"scraping.open_row_profile @{username}: {opened}")
    return {"success": bool(opened), "message": f"@{username} tapped={bool(opened)}",
            "details": {"username": username}}


@detection_action("scraping.is_list_limited")
def is_list_limited(a, p):
    """Detection: is the followers list LIMITED (Meta Verified / Business cap)?"""
    return a.detection.is_followers_list_limited()


@detection_action("scraping.is_list_end_reached")
def is_list_end_reached(a, p):
    """Detection: is the followers list END reached ('And X others' footer)? Scrape stop."""
    return a.detection.is_followers_list_end_reached()


@detection_action("scraping.is_suggestions_section")
def is_suggestions_section(a, p):
    """Detection: are we in the 'Suggested for you' section (2nd scrape stop)?"""
    return a.detection.is_in_suggestions_section()


# === List pagination =========================================================

@action("scraping.scroll_list_down")
def scroll_list_down(a, p):
    """Scroll the followers/following list down one page (production geometry) — the
    pagination of every list scrape."""
    ok = a.scroll.scroll_followers_list_down()
    return {"success": bool(ok), "message": f"list scrolled={ok}"}


@action("scraping.click_load_more")
def click_load_more(a, p):
    """Recovery: detect + click a 'load more' affordance on a stuck list. The production check
    answers None when the list shows no such affordance: on a follow list, not applicable."""
    ok = a.scroll.check_and_click_load_more()
    if ok is None and a.detection.is_followers_list_open():
        return absent_on_screen("scraping.click_load_more", device=a.device, platform="instagram", still_there=None,
                                what="load more affordance", where="on this list")
    return {"success": bool(ok), "message": f"load-more clicked={ok}"}


# === Shared post helpers =====================================================

@action("post.read_share_url")
def read_share_url(a, p):
    """Read the OPEN post's share URL (production get_post_url_from_share: open share sheet
    + copy link + read clipboard) — used to dedup posts. A post must be open."""
    from taktik.core.social_media.instagram.workflows.common.post_navigation import get_post_url_from_share
    url = get_post_url_from_share(a.device, extractors=a.popup.ui_extractors)
    return {"success": bool(url), "message": url or "no share URL read", "details": {"url": url}}


@detection_action("detection.is_reel_post")
def is_reel_post(a, p):
    """Detection: is the OPEN post a REEL (vs a feed photo/carousel)? Drives the scrape
    branch. A post must be open."""
    from taktik.core.social_media.instagram.workflows.common.detection import is_reel_post as _is_reel
    return _is_reel(a.device)
