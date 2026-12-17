"""Post actions for Instagram compat diagnostics."""

from loguru import logger

from bridges.tools.lab.actions.instagram import action, detection_action
from bridges.tools.lab.action_test.not_applicable import not_applicable
from bridges.tools.lab.action_test.params import lab_int, lab_texts
from taktik.core.shared.filtering.excluded_terms import ExcludedTerms
from taktik.core.social_media.instagram.actions.base.base_business.term_exclusion import check_post_terms
from taktik.core.social_media.instagram.actions.base.base_business.popup_handling import (
    COMMENTS_EMPTY,
    COMMENTS_OPENED,
)


@action("post.like")
def like_post(a, p):
    return a.click.like_post()


@action("post.unlike")
def unlike_post(a, p):
    return a.click.unlike_post()


@action("post.open_comments")
def open_comments(a, p):
    # Mirror production exactly, like post.open_likers below: the bot opens the thread via
    # the shared _open_comments_view flow (tap + empty-state guard + verifies the thread
    # actually opened), not the bare click_comment_button atomic which prod never calls.
    outcome = a.popup._open_comments_thread()
    if outcome == COMMENTS_EMPTY:
        return not_applicable("post.open_comments", "the post on screen has no comment yet (its empty thread closed again)")
    return outcome == COMMENTS_OPENED


@action("post.open_share")
def open_share(a, p):
    return a.click.click_share_button()


@action("post.save_post")
def save_post(a, p):
    return a.click.click_save_button()


@action("post.open_likers")
def open_likers(a, p):
    # Mirror production exactly: the bot opens the likers list via the shared
    # _open_likers_popup flow (reel-aware finder + verifies the popup actually
    # opened), not the bare click_likes_count atomic which prod never calls.
    is_reel = bool(p.get("is_reel")) if isinstance(p, dict) else False
    return a.popup._open_likers_popup(is_reel=is_reel)


@action("post.read_likers")
def read_likers(a, p):
    """Read the people in the OPEN likers popup, as the scraping and post URL workflows read them
    (`LikerExtractionMixin._extract_likers_after_click`): the visible handles, the popup scrolled
    until the count is reached or nothing new comes, then the popup closed. The likers popup must
    be open: without it, the reading refuses, no liker and no gesture (`post.open_likers` first).
    Param: max_likers (default 10). No gesture beyond the scroll."""
    usernames = a.popup._extract_likers_after_click(max_interactions=lab_int(p, "max_likers", 10), multiply_by=1)
    return {
        "success": bool(usernames),
        "message": f"{len(usernames)} liker(s): {', '.join(usernames[:10]) or 'none'}",
        "details": {"count": len(usernames), "usernames": usernames},
    }


@action("post.read_commenters")
def read_commenters(a, p):
    """List the people visible in the open comments thread.

    Same reader the scraping loop and the post-URL interaction loop use, so what the Lab
    reports here is literally what a run would walk.
    """
    from taktik.core.social_media.instagram.workflows.common.detection import (
        read_visible_commenters,
    )

    rows = read_visible_commenters(a.device, logger)
    usernames = [row["username"] for row in rows]
    return {
        "success": bool(usernames),
        "message": f"{len(usernames)} commenter(s): {', '.join(usernames[:10]) or 'none'}",
        "details": {"count": len(usernames), "usernames": usernames},
    }


@action("post.open_commenter_profile")
def open_commenter_profile(a, p):
    """Open the profile of a person of the open comments thread, and come back to the thread, as
    the commenters interaction loop does: its source (`make_commenters_source`) reads the authors,
    taps the author's element, waits for the profile as the loop does, and its return goes back to
    the thread. Param username (optional,
    else the first author on screen). A thread with no author on screen is a failure."""
    from types import SimpleNamespace

    from taktik.core.social_media.instagram.workflows.common.list_sources import make_commenters_source

    source = make_commenters_source(SimpleNamespace(device=a.device, logger=logger, scroll_actions=a.scroll))
    rows = source.get_visible()
    wanted = (p.get("username") or "").strip().lstrip("@").lower() if isinstance(p, dict) else ""
    row = next((r for r in rows if not wanted or r["username"].lower() == wanted), None)
    if row is None:
        named = f" named @{wanted}" if wanted else ""
        return {"success": False, "message": f"no author{named} on the thread",
                "details": {"visible": [r["username"] for r in rows]}}
    tapped = source.click(row["username"], row["element"])
    # The loop's own wait: a profile still loading is not a profile missed.
    on_profile = bool(tapped) and a.detection.wait_for_profile_screen(timeout=8.0)
    back = source.ensure_open() if tapped else True
    logger.info(f"post.open_commenter_profile @{row['username']}: profile={on_profile}, back on the thread={back}")
    return {"success": on_profile and back,
            "message": f"@{row['username']} profile opened={on_profile}, back on the thread={back}",
            "details": {"username": row["username"], "profile_opened": on_profile, "back_on_thread": back}}


@detection_action("post.is_liked")
def is_liked(a, p):
    """Is the framed post liked? The production like's own reading before it likes
    (`LikeOrchestration._is_post_already_liked`): on a list, the heart of the framed post's row,
    never the post above's, its row shown first when it runs under the bottom; off a list, the
    viewer's heart. None when that heart cannot be shown."""
    return a.like._is_post_already_liked()


@action("post.read_stats")
def read_stats(a, p):
    """Read the current post counters through the production UI extractors."""
    is_reel = bool(p.get("is_reel")) if isinstance(p, dict) else False
    likes = a.like.ui_extractors.extract_likes_count_from_ui(is_reel=is_reel)
    comments = a.like.ui_extractors.extract_comments_count_from_ui(is_reel=is_reel)
    return {
        "success": True,
        "message": f"likes={likes}, comments={comments}",
        "details": {"likes": likes, "comments": comments, "is_reel": is_reel},
    }


@action("post.navigate_next")
def navigate_next(a, p):
    """Advance to the next post in the in-viewer sequence with the humanised swipe
    (sampled geometry, randomised distance) instead of the old fixed 78%->21%
    gesture. Must be run while a post is open."""
    scroll = a.like.scroll_actions
    scroll._last_landing = None
    ok = a.like._navigate_to_next_post_in_sequence()
    decision = dict(getattr(scroll, "_last_advance_behavior", {}))
    snapshot = getattr(scroll, "_behavior_snapshot", lambda: {})()
    landing = getattr(scroll, "_last_landing", None) or {}
    land = landing.get("land_ratio")
    return {
        "success": bool(ok),
        "message": (
            f"navigated to next post={ok} mode={decision.get('mode')} "
            f"style={decision.get('style')} energy={decision.get('energy')} | header "
            f"{'?' if land is None else f'{land:.1%}'} below the top of the list, "
            f"framed={landing.get('framed')} corrected={landing.get('corrected')} "
            f"header pulled back={landing.get('header_pulled_back')}"
        ),
        "details": {"advance_decision": decision, "landing": landing, "behavior_state": snapshot},
    }


@action("post.like_target")
def like_target(a, p):
    """Where a like of the framed post would go, without liking: its media (double tap, never
    played on a video) and the heart of its own row, read by the production like (`LikeOrchestration._framed_like_target`,
    `PostReadingMixin.framed_post_like_target`). When that heart is off the screen, the like first
    tries to bring its row up (`post.show_framed_buttons`)."""
    target = a.like._framed_like_target()
    if target is None:
        return {"success": False, "message": "ecran illisible : aucun like"}
    if not target.get("list"):
        return {"success": True, "message": "hors liste de posts (visionneuse plein ecran) : like de la visionneuse",
                "details": target}
    if target.get("heart") is None:
        return {"success": False,
                "message": (f"le coeur du post cadre n'est pas a l'ecran ({target.get('identity') or 'aucun post cadre'}) : "
                            f"le like montrera d'abord sa rangee (post.show_framed_buttons)"),
                "details": target}
    region = a.like._double_tap_region(target["media"]) if target.get("media") else None
    return {
        "success": True,
        "message": (f"{target.get('identity')} | "
                    f"{'video : coeur seul' if target.get('video') else f'double tap {region}'} | "
                    f"coeur {target.get('heart')} | "
                    f"deja aime={target.get('liked')}"),
        "details": {**target, "double_tap_region": region},
    }


@action("post.show_framed_buttons")
def show_framed_buttons(a, p):
    """The framed post's heart runs under the bottom of the list: the short drag the like takes
    first to bring its button row up, and the check that the post is still the same, without
    liking (`LikeOrchestration._show_framed_post_heart`, `PostReadingMixin.show_framed_post_buttons`).
    Reports where the header was and went, the drag, and the heart then."""
    before = a.like._framed_like_target()
    if before is None or not before.get("list"):
        return {"success": False, "message": "hors liste de posts ou ecran illisible : rien a montrer",
                "details": {"before": before}}
    if before.get("heart") is not None:
        return {"success": True, "message": f"coeur deja a l'ecran, aucun geste ({before.get('identity')})",
                "details": {"before": before}}
    shown = a.like._show_framed_post_heart(before.get("identity"))
    reveal = dict(getattr(a.like.scroll_actions, "_last_buttons_reveal", None) or {})
    reveal.pop("target", None)
    details = {"before": before, "after": shown, "reveal": reveal}
    if shown is None:
        return {"success": False,
                "message": (f"aucun like : coeur non montre ({reveal.get('reason')}, "
                            f"en-tete {reveal.get('header_before')} -> {reveal.get('header_after')})"),
                "details": details}
    return {
        "success": True,
        "message": (f"{shown.get('identity')} | glisser {reveal.get('lifted_px')} px, en-tete "
                    f"{reveal.get('header_before')} -> {reveal.get('header_after')} | coeur {shown.get('heart')} | "
                    f"deja aime={shown.get('liked')}"),
        "details": details,
    }


@action("post.return_to_profile")
def return_to_profile(a, p):
    """Return from an open post back to the profile grid (back button, else a
    humanised downward swipe)."""
    ok = a.like._return_to_profile_from_post()
    decision = dict(getattr(a.like.scroll_actions, "_last_behavior_gesture", {}))
    return {
        "success": bool(ok),
        "message": f"returned to profile={ok} style={decision.get('style')}",
        "details": {
            "gesture_decision": decision,
            "behavior_state": a.like._behavior_state_snapshot(),
        },
    }


@action("post.return_to_grid_and_reopen")
def return_to_grid_and_reopen(a, p):
    """Exercise the production alternate sequence: leave the viewer and open another grid post."""
    posts_count = max(0, int(p.get("posts_count", 0)))
    username = str(p.get("username") or "") or None
    ok = a.like._return_to_grid_and_open_another_post(posts_count, username=username)
    decision = dict(getattr(a.like.scroll_actions, "_last_behavior_gesture", {}))
    return {
        "success": bool(ok),
        "message": f"retour grille + reouverture={ok} style={decision.get('style')}",
        "details": {
            "gesture_decision": decision,
            "behavior_state": a.like._behavior_state_snapshot(),
        },
    }


@action("post.check_excluded_terms")
def check_excluded_terms(a, p):
    """The account's excluded terms on the FRAMED post, as the like and the comment check them before
    any gesture (`term_exclusion.check_post_terms`, the production function): with post terms its
    caption is read whole (expanded when truncated, looked for by one or two reading drags when it sits
    under the bottom of the screen, the post brought back after; in the full-screen Reel viewer, its
    collapsed caption tapped open, read, tapped closed), with profile terms its author's handle. Says the verdict, never likes nor comments. `profile_terms` and `post_terms`: texts
    separated by commas."""
    terms = ExcludedTerms(profile_terms=lab_texts(p, "profile_terms"), post_terms=lab_texts(p, "post_terms"))
    if not terms.profile_terms and not terms.post_terms:
        raise ValueError("Lab parameters 'profile_terms' and 'post_terms' are both empty: no term to check")
    verdict = check_post_terms(a.like, terms=terms)
    if verdict.allowed:
        message = f"post de @{verdict.author or '?'} : aucun terme exclu"
    elif verdict.term is None:
        message = f"post de @{verdict.author or '?'} écarté : {verdict.reason}"
    else:
        message = f"post de @{verdict.author or '?'} écarté : {verdict.reason} « {verdict.term} » ({verdict.place})"
    return {
        "success": True,
        "message": message,
        "details": {
            "allowed": verdict.allowed,
            "reason": verdict.reason,
            "term": verdict.term,
            "place": verdict.place,
            "author": verdict.author,
            "identity": verdict.identity,
        },
    }


@action("post.read_context")
def read_post_context(a, p):
    """Author, publish date, window and caption of the FRAMED post.

    The exact context the AI smart comment grounds on — same production path
    (PostReadingMixin.framed_post_context + clean_post_caption), so what the Lab
    reports here is literally what the comment model would be given.
    """
    from taktik.core.social_media.instagram.ui.caption_hygiene import (
        clean_post_caption,
    )

    ctx = a.scroll.framed_post_context()
    if not ctx:
        return {"success": False,
                "message": "aucun post cadre (pas de header visible dans le dump)"}
    cleaned = clean_post_caption(ctx.get("caption_text"), author_hint=ctx.get("author"))
    flags = []
    if cleaned.truncated:
        flags.append("tronquee")
    if cleaned.mangled:
        flags.append("emoji manges par le dump")
    if not cleaned.has_substance:
        flags.append("sans matiere")
    caption_note = f"caption {len(cleaned.text)} car." + (f" ({', '.join(flags)})" if flags else "")
    return {
        "success": True,
        "message": f"@{ctx.get('author') or '?'} | {ctx.get('header_desc') or 'header sans date'} | {caption_note}",
        "details": {
            "author": ctx.get("author"),
            "header_desc": ctx.get("header_desc"),
            "caption_clean": cleaned.text,
            "caption_raw": ctx.get("caption_text"),
            "caption_truncated": cleaned.truncated,
            "caption_mangled": cleaned.mangled,
            "caption_has_substance": cleaned.has_substance,
            "header_bounds": ctx.get("header_bounds"),
            "buttons_bounds": ctx.get("buttons_bounds"),
            "window_bottom": ctx.get("window_bottom"),
        },
    }
