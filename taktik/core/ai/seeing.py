"""The words every call to a model that SEES shares: why it gave no answer, how its answer is read, what
"adult" means.

Two calls send a picture and act on what the model says of it: the first lock of a comment
(`comments/double_lock.py`, one post) and the look (`look.py`, several items in one picture). Both fail
closed with the same reasons (`UNAVAILABLE_*`), read their JSON answer the same way (`answer_object`)
and give "adult" the same meaning (`ADULT_CONTENT`), so a post the lock would leave is the item the look
flags. Pure: no provider, no platform, no screen.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional, Tuple

# Why a model that sees gave no answer that can be acted on.
UNAVAILABLE_FAILED = "failed"          # the call failed, timed out, or came back empty
UNAVAILABLE_UNREADABLE = "unreadable"  # an answer with nothing that can be read in it
UNAVAILABLE_NO_IMAGE = "no_image"      # nothing to show the model: it answers seeing, or not at all
UNAVAILABLE_UNMEASURED = "unmeasured"  # the provider's model was never measured on this task

# The one word for sexual content, in the lock's refusals and in the look's ratings.
ADULT = "adult"

# What "adult" covers, and what it never covers on its own. Benched on 2026-12-13 in this wording (the
# first lock of a comment, `comments/double_lock.py`).
ADULT_CONTENT = ("nudity or near-nudity, a sexual object or sex toy, lingerie or boudoir shots, or a sexual "
                 "innuendo")
NOT_ADULT_ON_ITS_OWN = ("Swimwear at the beach or the pool, sportswear, and a body in a competition or a "
                        "training session")


def answer_object(raw: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """The JSON object of a model's answer, between its first `{` and its last `}` (a fence or a sentence
    around it is ignored), with an empty reason; or None and why it cannot be read, the answer's start quoted."""
    text = (raw or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None, f"no JSON in the answer: {text[:120]!r}"
    try:
        answer = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        return None, f"unreadable JSON ({exc}): {text[:120]!r}"
    if not isinstance(answer, dict):
        return None, f"no JSON object in the answer: {text[:120]!r}"
    return answer, ""


__all__ = [
    "ADULT",
    "ADULT_CONTENT",
    "NOT_ADULT_ON_ITS_OWN",
    "UNAVAILABLE_FAILED",
    "UNAVAILABLE_NO_IMAGE",
    "UNAVAILABLE_UNMEASURED",
    "UNAVAILABLE_UNREADABLE",
    "answer_object",
]
