"""A post read and judged for a comment by AI, before any gesture on it.

The AI comment hook (`workflows/common/ai_hooks.py`) reads the framed post (its caption expanded, its
picture framed), judges it (the account's excluded terms, the language, the first lock of
`taktik/core/ai/comments/double_lock.py`) and keeps what it read here. The walk of a profile's posts asks
for it before the like (`LikeOrchestration.judge_post_before_comment`), then hands it to the comment step,
which writes through the second lock without reading the post again. Like a Symfony DTO: data, no screen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from taktik.core.ai.comments.double_lock import CommentDecision
from taktik.core.social_media.instagram.actions.base.base_business.term_exclusion import PostVerdict


@dataclass(frozen=True)
class PreparedComment:
    """What the comment of one post is decided and written on.

    skip_stage      a `CommentSkipStage` of the contract when no comment goes on this post (already said
                    on the `comment_skip` action), None when the second lock may write
    skip_reason     why, in words, for the log and the card
    post_checked    the excluded terms' verdict on this same reading; None when the account has none
    identity        the framed post the reading was made on (its header's description), if read
    decision        the first lock's answer, when it was asked
    """

    username: str
    skip_stage: Optional[str] = None
    skip_reason: str = ""
    post_checked: Optional[PostVerdict] = None
    identity: Optional[str] = None
    decision: Optional[CommentDecision] = None
    caption: str = ""
    published: str = ""
    author: str = ""
    screenshot_path: Optional[str] = None
    comment_language: Optional[str] = None
    base_language: Optional[str] = None

    @property
    def leave_profile(self) -> bool:
        """The first lock saw sexual content: no like, no comment, and the walk leaves the profile."""
        return self.decision is not None and self.decision.leave_profile

    @property
    def bound_verdict(self) -> PostVerdict:
        """The verdict a gesture after this judgement acts on: the excluded terms' one when the account has
        terms, else a verdict on the post read (its author, its identity). A like or a comment given it goes
        to this same post only (`term_exclusion.still_the_post_checked`), never to the one that slid in."""
        if self.post_checked is not None:
            return self.post_checked
        return PostVerdict(author=self.author, identity=self.identity)


__all__ = ["PreparedComment"]
