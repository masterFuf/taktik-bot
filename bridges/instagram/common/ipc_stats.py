"""Stats IPC helpers for Instagram bridge runtime."""

from __future__ import annotations

from typing import Any, Mapping

from bridges.common.bridge_base import _ipc, logger


def send_stats(likes: int = 0, follows: int = 0, comments: int = 0, profiles: int = 0, unfollows: int = 0):
    """Send legacy stats update to desktop app."""
    _ipc.send("stats", likes=likes, follows=follows, comments=comments, profiles=profiles, unfollows=unfollows)


def send_instagram_stats(counters: Mapping[str, Any]) -> None:
    """Send the run's live counters to the desktop app (`InstagramIpcMixin.instagram_stats`).

    `posts_engaged` is what a run that never opens a profile actually produces — the feed
    workflow, and the hashtag plan that only engages posts. Without it those runs reported
    nothing at all: the panel showed zeroes, and the session was filed as empty and hidden.
    """
    _ipc.instagram_stats(counters)


def _on_stats_update(stats_dict: dict):
    """Callback for BaseStatsManager to send stats via IPC."""
    send_instagram_stats(stats_dict)


def setup_stats_callback():
    """Setup the stats callback on BaseStatsManager for IPC updates."""
    try:
        from taktik.core.social_media.instagram.actions.base.stats import BaseStatsManager

        original_init = BaseStatsManager.__init__

        def patched_init(self, *args, **kwargs):
            original_init(self, *args, **kwargs)
            self.set_on_stats_callback(_on_stats_update)

        BaseStatsManager.__init__ = patched_init
        logger.info("\u2705 Stats IPC callback configured for BaseStatsManager")
    except Exception as e:
        logger.warning(f"Could not setup stats callback: {e}")
