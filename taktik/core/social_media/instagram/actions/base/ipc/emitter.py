"""Centralized IPC event emitter for Instagram workflows.

The launching bridge injects the adapter that owns stdout JSON emission.
Standalone/CLI runs simply keep this emitter as a no-op.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from loguru import logger

log = logger.bind(module="instagram-ipc-emitter")

_bridge_adapter = None


def _get_bridge():
    """Return the injected bridge adapter, if one is available."""
    return _bridge_adapter


class IPCEmitter:
    """Centralized IPC event emission for Instagram actions."""

    @staticmethod
    def configure_bridge_adapter(adapter: Any) -> None:
        """Inject the bridge/base module used to emit stdout JSON events."""
        global _bridge_adapter
        _bridge_adapter = adapter

    @staticmethod
    def clear_bridge_adapter() -> None:
        """Clear the bridge adapter for tests or standalone runs."""
        global _bridge_adapter
        _bridge_adapter = None

    @staticmethod
    def emit_follow(username: str, success: bool = True, profile_data: Optional[Dict[str, Any]] = None) -> None:
        """Emit a follow event to the frontend WorkflowAnalyzer."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_follow_event"):
                bridge.send_follow_event(username, success=success, profile_data=profile_data)
        except Exception as exc:
            log.debug(f"IPC follow event error: {exc}")

    @staticmethod
    def emit_like(username: str, likes_count: int = 1, profile_data: Optional[Dict[str, Any]] = None) -> None:
        """Emit a like event to the frontend WorkflowAnalyzer."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_like_event"):
                bridge.send_like_event(username, likes_count=likes_count, profile_data=profile_data)
        except Exception as exc:
            log.debug(f"IPC like event error: {exc}")

    @staticmethod
    def emit_story(
        username: str,
        stories_watched: int = 1,
        stories_liked: int = 0,
        profile_data: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Emit a story watch/like event to the frontend WorkflowAnalyzer."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_story_event"):
                bridge.send_story_event(
                    username,
                    stories_watched=stories_watched,
                    stories_liked=stories_liked,
                    profile_data=profile_data,
                )
        except Exception as exc:
            log.debug(f"IPC story event error: {exc}")

    @staticmethod
    def emit_profile_visit(username: str, source: Optional[Dict[str, str]] = None) -> None:
        """Emit a profile visit event to the frontend.

        `source`: where the profile came from (`{'kind': 'target', 'value': <handle>}`, a hashtag, a
        post link), when the run works sources (`contact_source`); the line carries none otherwise.
        """
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_instagram_profile_visit"):
                bridge.send_instagram_profile_visit(username, source=source)
        except Exception as exc:
            log.debug(f"IPC profile visit error: {exc}")

    @staticmethod
    def emit_profile_captured(
        username: str,
        profile_data: Optional[Dict[str, Any]] = None,
        profile_pic_base64: Optional[str] = None,
    ) -> None:
        """Emit a profile_captured event with optional base64 profile image."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_profile_captured"):
                bridge.send_profile_captured(
                    username,
                    profile_data=profile_data,
                    profile_pic_base64=profile_pic_base64,
                )
        except Exception as exc:
            log.debug(f"IPC profile_captured event error: {exc}")

    @staticmethod
    def emit_profile_skipped(username: str, reason: str = "already_in_db", detail: Optional[str] = None) -> None:
        """Emit a profile_skipped event to the Taktik Agent panel.

        ``detail`` carries an optional human hint the desktop appends to the localized
        reason (e.g. the original filter reason for ``already_filtered``, or the day count
        since the last interaction for ``already_processed``). Optional / backward-compatible.
        """
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_profile_skipped"):
                bridge.send_profile_skipped(username, reason=reason, detail=detail)
        except Exception as exc:
            log.debug(f"IPC profile_skipped event error: {exc}")

    @staticmethod
    def emit_reaction_seen(username: str, kind: str, post_url: str, post_author: Optional[str] = None,
                           text: Optional[str] = None) -> None:
        """Emit who liked or commented a post (`reaction_seen`). The text never goes to the log."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_reaction_seen"):
                bridge.send_reaction_seen(username, kind=kind, post_url=post_url, post_author=post_author, text=text)
        except Exception as exc:
            log.warning(f"IPC reaction_seen event not sent: {type(exc).__name__}")

    @staticmethod
    def emit_profile_classification(username: str, classification: Dict[str, Any],
                                   result: str = "", screenshot: Optional[str] = None,
                                   model: Optional[str] = None, provider: Optional[str] = None,
                                   cost_usd: Optional[float] = None) -> None:
        """Emit an AI profile classification so the desktop PERSISTS it (front owns the DB/sync).

        Mirrors the scraping path: the desktop upserts niche/profession/gender/age into the
        canonical qualification store. Used by the interaction hook, which previously classified a
        profile (paying for the vision call) but never sent it, so the niche was lost and re-paid
        for on the next pass. No-op in standalone (no bridge adapter).

        `model` is the model that ACTUALLY answered, as reported by the transport. Carrying it is
        what lets a stored qualification say who produced it: without it the desktop wrote the
        literal 'profile_ai' — a source tag, not a model — on every row, and 14 901 qualifications
        landed with no way to tell one model from another. That matters the day the classifier
        model changes: the comparison of what each one gives IN PRODUCTION can only be made on
        rows that name it, and a row written before the change can never be re-attributed."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_instagram_profile_classification"):
                bridge.send_instagram_profile_classification(
                    username, classification, result=result, screenshot=screenshot,
                    model=model, provider=provider, cost_usd=cost_usd,
                )
        except Exception as exc:
            log.debug(f"IPC profile classification event error: {exc}")

    @staticmethod
    def emit_action(action_type: str, username: str, data: Optional[Dict[str, Any]] = None) -> None:
        """Emit a generic action event to the frontend."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_instagram_action"):
                bridge.send_instagram_action(action_type, username, data or {})
        except Exception as exc:
            log.debug(f"IPC action event error: {exc}")

    @staticmethod
    def emit_feed_decision(
        author: Optional[str],
        action: str,
        reason: Optional[str] = None,
        comment: Optional[str] = None,
        visit_profile: bool = False,
    ) -> None:
        """Emit a per-post feed decision for the Taktik Agent copilot (classic feed
        workflow). action is 'like' | 'like_comment' | 'skip'. Reuses the
        agent_decision wire event the desktop already renders as a feed card."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_feed_decision"):
                bridge.send_feed_decision(author, action, reason, comment, visit_profile)
        except Exception as exc:
            log.debug(f"IPC feed_decision error: {exc}")

    @staticmethod
    def emit_unfollow(username: str, success: bool = True) -> None:
        """Emit an unfollow event to the frontend."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_unfollow_event"):
                bridge.send_unfollow_event(username, success=success)
        except Exception as exc:
            log.debug(f"IPC unfollow event error: {exc}")

    @staticmethod
    def emit_unfollow_plan(mode: str, candidates: int, refusals: Optional[Dict[str, int]] = None) -> None:
        """Emit what the unfollow decided before touching the screen: how many candidates, and
        how many accounts each rule kept (whitelist, bot follows only, follow too recent...)."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_unfollow_plan"):
                bridge.send_unfollow_plan(mode=mode, candidates=candidates, refusals=dict(refusals or {}))
        except Exception as exc:
            log.debug(f"IPC unfollow plan event error: {exc}")

    @staticmethod
    def emit_stats(
        likes: int = 0,
        follows: int = 0,
        comments: int = 0,
        profiles: int = 0,
        unfollows: int = 0,
    ) -> None:
        """Emit a legacy stats update to the frontend."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_stats"):
                bridge.send_stats(
                    likes=likes,
                    follows=follows,
                    comments=comments,
                    profiles=profiles,
                    unfollows=unfollows,
                )
        except Exception as exc:
            log.debug(f"IPC stats event error: {exc}")

    @staticmethod
    def emit_current_post(
        author: str,
        likes_count: Optional[int] = None,
        comments_count: Optional[int] = None,
        caption: Optional[str] = None,
        hashtag: Optional[str] = None,
    ) -> None:
        """Emit current post metadata to the frontend."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_current_post"):
                bridge.send_current_post(
                    author=author,
                    likes_count=likes_count,
                    comments_count=comments_count,
                    caption=caption,
                    hashtag=hashtag,
                )
        except Exception as exc:
            log.debug(f"IPC current_post event error: {exc}")

    @staticmethod
    def emit_post_skipped(author: str, reason: str = "already_processed", hashtag: Optional[str] = None) -> None:
        """Emit post skipped metadata to the frontend."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_post_skipped"):
                bridge.send_post_skipped(author=author, reason=reason, hashtag=hashtag)
        except Exception as exc:
            log.debug(f"IPC post_skipped event error: {exc}")

    @staticmethod
    def emit_term_exclusion(
        reason: str,
        username: Optional[str],
        term: Optional[str] = None,
        place: Optional[str] = None,
    ) -> None:
        """Say a profile or a post left out for the account's excluded terms (`term_exclusion`)."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_term_exclusion"):
                bridge.send_term_exclusion(reason=reason, username=username, term=term, place=place)
        except Exception as exc:
            log.warning(f"IPC term_exclusion event error ({reason}, @{username}): {exc}")

    @staticmethod
    def emit_scraping_profile_visit(username: str, profile_data: Optional[Dict[str, Any]] = None) -> None:
        """Emit a profile-visit event during scraping."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_scraping_profile_visit"):
                bridge.send_scraping_profile_visit(username, profile_data=profile_data)
        except Exception as exc:
            log.debug(f"IPC scraping_profile_visit error: {exc}")

    @staticmethod
    def emit_scraping_dq_progress(username: str, count: int, max_count: int) -> None:
        """Emit live following-collection progress during deep qualify."""
        bridge = _get_bridge()
        if not bridge:
            return
        try:
            if hasattr(bridge, "send_scraping_dq_progress"):
                bridge.send_scraping_dq_progress(username, count, max_count)
        except Exception as exc:
            log.debug(f"IPC scraping_dq_progress error: {exc}")


__all__ = ["IPCEmitter"]
