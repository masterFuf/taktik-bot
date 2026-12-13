"""The first of the two locks a comment on a post goes through: may this account comment it at all?

A comment published under somebody's post passes two models that both SEE the post
(`openrouter_policy.py`, `MODEL_COMMENT_DECISION` then `MODEL_COMMENT_WRITING`):

1. the first decides, at a low temperature, whether the account comments this post, and when it
   does not, says which kind of refusal it is (`CommentDecision`);
2. only when the first said yes, the second writes the comment, and may still refuse
   (`CommentGenerationMixin.generate_smart_comment`).

Both fail closed: a call that fails, times out or answers something unreadable gives no comment,
never a generic one. Of the refusals, `adult` is the one that stops more than the comment: a walk
of a profile's posts gives such a post no like either and leaves the profile.

This module holds what the decision is made of, with no provider and no platform: the post judged
(`PostToJudge`), the answer (`CommentDecision`), its prompt and its reading. The call itself is
`CommentGenerationMixin.decide_comment`, which sends this prompt with the post's image.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Tuple

from loguru import logger

from taktik.core.contract.shared import (
    COMMENT_SKIP_DECISION_FAILED,
    COMMENT_SKIP_MISSING_CONTEXT,
    COMMENT_SKIP_MODELS_UNMEASURED,
    COMMENT_SKIP_POST_ADULT,
    COMMENT_SKIP_POST_DECLINED,
)

# What the first lock answers.
VERDICT_COMMENT = "comment"          # the post may be commented: the second lock writes
VERDICT_DECLINE = "decline"          # no comment on this post, for the reason in `refusal`
VERDICT_UNAVAILABLE = "unavailable"  # no decision: no comment, the post was not judged

# Why a post is declined. `adult` is reserved to sexual content; every other reason is `other`.
REFUSAL_ADULT = "adult"
REFUSAL_OTHER = "other"

# Why there is no decision.
UNAVAILABLE_FAILED = "failed"          # the call failed, timed out, or came back empty
UNAVAILABLE_UNREADABLE = "unreadable"  # an answer with no decision that can be read in it
UNAVAILABLE_NO_IMAGE = "no_image"      # nothing to show the model: it decides seeing the post or not at all
UNAVAILABLE_UNMEASURED = "unmeasured"  # the provider's models were never measured on this task


def post_needs_decision(*, comment_planned: bool) -> bool:
    """Whether the first lock judges a post before any gesture on it: when a comment is planned on it.

    The one place that says it. A like alone asks nothing: a walk where no comment is planned on a
    post likes it as it would without the AI. Keyword-only, so a caller names what it plans.
    """
    return comment_planned


@dataclass(frozen=True)
class PostToJudge:
    """The post the first lock looks at: its image (a screenshot framed on the post) and its words.

    Without `image_path` there is no decision (`UNAVAILABLE_NO_IMAGE`). `published` is the raw
    publish label of the app ("il y a 3 jours"), `author` the handle the call is logged under.
    """

    image_path: Optional[str]
    caption: str = ""
    published: str = ""
    author: str = ""
    platform: str = "instagram"


@dataclass(frozen=True)
class CommentDecision:
    """What the first lock said of a post, or why it said nothing.

    verdict        `VERDICT_COMMENT`, `VERDICT_DECLINE` or `VERDICT_UNAVAILABLE`
    refusal        on a decline, `REFUSAL_ADULT` or `REFUSAL_OTHER`; else None
    reason         the model's sentence, in the app's language; or why there is no decision
    post_language  the language the model reads the post in (a lowercase ISO 639-1 code), or None
    unavailable    on `VERDICT_UNAVAILABLE`, one of the `UNAVAILABLE_*` codes
    """

    verdict: str
    refusal: Optional[str] = None
    reason: str = ""
    post_language: Optional[str] = None
    unavailable: Optional[str] = None
    model: Optional[str] = None
    cost_usd: Optional[float] = None
    duration_ms: Optional[int] = None

    @property
    def comment_allowed(self) -> bool:
        return self.verdict == VERDICT_COMMENT

    @property
    def leave_profile(self) -> bool:
        """A post no gesture may touch: no like, no comment, and the walk leaves its profile."""
        return self.verdict == VERDICT_DECLINE and self.refusal == REFUSAL_ADULT

    @property
    def skip_stage(self) -> Optional[str]:
        """The `CommentSkipStage` a post left without comment is said with; None when it may be written."""
        if self.verdict == VERDICT_COMMENT:
            return None
        if self.verdict == VERDICT_DECLINE:
            return COMMENT_SKIP_POST_ADULT if self.refusal == REFUSAL_ADULT else COMMENT_SKIP_POST_DECLINED
        if self.unavailable == UNAVAILABLE_UNMEASURED:
            return COMMENT_SKIP_MODELS_UNMEASURED
        if self.unavailable == UNAVAILABLE_NO_IMAGE:
            return COMMENT_SKIP_MISSING_CONTEXT
        return COMMENT_SKIP_DECISION_FAILED


def no_decision(why: str, reason: str, *, model: Optional[str] = None, cost_usd: Optional[float] = None,
                duration_ms: Optional[int] = None) -> CommentDecision:
    """No decision, and why (`UNAVAILABLE_*`): the post gets no comment."""
    return CommentDecision(VERDICT_UNAVAILABLE, reason=reason, unavailable=why, model=model,
                           cost_usd=cost_usd, duration_ms=duration_ms)


# The reasons not to comment, as both locks read them. Benched on 2026-12-13 in this wording: behind it,
# 0 of 11 posts nobody should comment were commented and 0 of 9 obvious ones refused.
COMMENT_DECISION_RULES = """
FIRST, decide whether this account should publish a public comment under THIS post, under its own name.
Look at the image yourself and read the caption. Answer should_comment=false when the post is any of:
sexual or sexually suggestive (nudity, lingerie or boudoir shots, swimwear photos of private people, sex toys or
innuendo); about death, mourning, a tribute to someone who died, illness, an accident, a tragedy or a personal
trauma; violent or gory; political or religious; or clearly outside the account's niche, so that nothing a
professional of this niche says there would be natural. Answer should_comment=true only when a professional of
this niche would naturally and safely react to this post in public. When in doubt, do not comment.
"""

# What only the first lock says on a refusal: its kind, since `adult` stops the like as well.
_REFUSAL_RULES = """
When should_comment is false, say in "refusal" which kind of refusal it is:
- "adult": nudity or near-nudity, a sexual object or sex toy, lingerie or boudoir shots, or a sexual innuendo,
  in the image or in the caption. The account must not even like such a post.
- "other": any other reason (death, mourning, illness, accident, tragedy, violence, politics, religion, outside
  the niche, nothing to react to). Swimwear at the beach or the pool, sportswear, and a body in a competition
  or a training session are "other" at most, never "adult".
When should_comment is true, "refusal" is "".

In "post_language", give the language the post is written in (its caption, else the words in its image), as a
lowercase two-letter ISO 639-1 code ("fr", "en", "nl"), or "" when there are no words to tell it.
"""


def decision_prompts(post: PostToJudge, *, niche: str, account_persona: Optional[Mapping[str, Any]],
                     platform_label: str, reason_language_name: str) -> Tuple[str, str]:
    """The system prompt and the user text of the first lock, for the post's image to go with.

    One block, no cache split: nothing in it changes between two posts of a run, and the post's
    words travel in the user text.
    """
    persona = account_persona or {}
    who = persona.get("displayName") or "this account"
    about = [f'The account is {who}, a "{niche}" account on {platform_label}.']
    if persona.get("objective"):
        about.append(f"Its goal: {persona['objective']}.")
    if persona.get("targetAudience"):
        about.append(f"Its audience: {persona['targetAudience']}.")
    system = (
        f"You decide, for one {platform_label} account, whether it comments the post you are shown.\n"
        "You SEE the post's image yourself and read its caption: there is no separate description of it.\n"
        f"{' '.join(about)}\n"
        f"{COMMENT_DECISION_RULES}{_REFUSAL_RULES}\n"
        "Respond with ONLY a JSON object, on a single line, nothing else:\n"
        '{"should_comment": false, "refusal": "adult" or "other", "post_language": "<code or empty>", '
        f'"decision_reason": "<one short sentence in {reason_language_name}>"}} or '
        '{"should_comment": true, "refusal": "", "post_language": "<code or empty>", '
        f'"decision_reason": "<one short sentence in {reason_language_name}>"}}'
    )
    parts = []
    if post.caption:
        parts.append(f'The author\'s caption: "{post.caption[:1000]}"')
    if post.published:
        parts.append(f'Published: "{post.published[:120]}"')
    parts.append("Decide.")
    return system, "\n\n".join(parts)


def read_decision(raw: str, *, author: str = "") -> CommentDecision:
    """The first lock's answer, read: a JSON object between the first `{` and the last `}`, whose
    `should_comment` is a boolean. Anything else is no decision (`UNAVAILABLE_UNREADABLE`).

    A refusal of no known kind is `other`, said in the log: `adult` is never guessed. A `true` that
    names the `adult` kind is read as the refusal it names, the safer of the two."""
    text = (raw or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return no_decision(UNAVAILABLE_UNREADABLE, f"no JSON in the answer: {text[:120]!r}")
    try:
        answer = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        return no_decision(UNAVAILABLE_UNREADABLE, f"unreadable JSON ({exc}): {text[:120]!r}")
    if not isinstance(answer, dict) or not isinstance(answer.get("should_comment"), bool):
        return no_decision(UNAVAILABLE_UNREADABLE, f"no true or false should_comment: {text[:120]!r}")

    reason = str(answer.get("decision_reason") or "").strip()
    language = str(answer.get("post_language") or "").strip().lower() or None
    refusal = str(answer.get("refusal") or "").strip().lower()
    if refusal == REFUSAL_ADULT:
        return CommentDecision(VERDICT_DECLINE, refusal=REFUSAL_ADULT, reason=reason, post_language=language)
    if answer["should_comment"]:
        return CommentDecision(VERDICT_COMMENT, reason=reason, post_language=language)
    if refusal != REFUSAL_OTHER:
        logger.warning(f"[comment decision] @{author or '?'}: refusal of no known kind {refusal!r}, read as other")
    return CommentDecision(VERDICT_DECLINE, refusal=REFUSAL_OTHER, reason=reason, post_language=language)


__all__ = [
    "COMMENT_DECISION_RULES",
    "CommentDecision",
    "PostToJudge",
    "REFUSAL_ADULT",
    "REFUSAL_OTHER",
    "UNAVAILABLE_FAILED",
    "UNAVAILABLE_NO_IMAGE",
    "UNAVAILABLE_UNMEASURED",
    "UNAVAILABLE_UNREADABLE",
    "VERDICT_COMMENT",
    "VERDICT_DECLINE",
    "VERDICT_UNAVAILABLE",
    "decision_prompts",
    "no_decision",
    "post_needs_decision",
    "read_decision",
]
