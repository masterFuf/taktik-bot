"""The home feed likes and comments only a post an AI judged: a feed run without a judge does not start.

The Feed judges each post before any gesture on it (`post_needs_decision(in_feed=True)`), with the judge the
AI comment hook installs (`LikeOrchestration.judge_post_before_comment`). A run whose AI cannot judge (the AI
off, its comments off, or comment models nobody measured at its provider) would browse the feed and give no
gesture at all: it is refused before the phone is touched, and says why. Of the two ways out, a feed that does
not start and a feed that starts to only watch, the first: a run that cannot do what it was planned for says
so at once. A feed that plans no gesture on its posts (the suggestions-only run, a like share at 0) needs no
judge.
"""

from typing import Any, Mapping, Optional

from taktik.core.shared.diagnostics.run_halt import RunRefused


class FeedNeedsAiError(RunRefused):
    """A feed run that would like or comment posts, and whose AI cannot judge them: no run starts."""

    error_code = "FEED_NEEDS_AI"

    def __init__(self, device_id: str, why: str):
        super().__init__(device_id, f"the feed likes and comments only posts an AI judged, and {why}; the run did not start")


def feed_plans_gestures(action: Mapping[str, Any]) -> bool:
    """Whether a feed action may like or comment the posts it browses. A comment comes only after a like
    (`FeedBusiness.interact_with_feed`), so a like share at 0 plans none; the suggestions-only run engages
    no post."""
    if action.get("type") != "feed":
        return False
    if action.get("follow_suggestions") and action.get("suggestions_only"):
        return False
    return (action.get("like_percentage", 100) or 0) > 0


def why_no_feed_judge(ai_config: Mapping[str, Any], ai_service: Any) -> Optional[str]:
    """Why this run has no judge of the feed's posts, or None when it has one: the AI on, its comments on
    (`install_instagram_ai_hooks` installs the judge with the comment hook) and the comment models measured
    at its provider (`AIService.comment_models_measured`)."""
    if ai_service is None:
        return "the AI is off for this run"
    if not ai_config.get("smartComments"):
        return "the AI comments are off for this run"
    if not ai_service.comment_models_measured:
        return f"the comment models are not measured at {ai_service.provider}"
    return None


def refuse_feed_without_judge(workflow_config: Mapping[str, Any], ai_config: Mapping[str, Any],
                              ai_service: Any, device_id: Optional[str]) -> None:
    """Raise `FeedNeedsAiError` for a feed run that plans gestures and has no judge; nothing otherwise."""
    if not any(feed_plans_gestures(action) for action in workflow_config.get("actions") or ()):
        return
    why = why_no_feed_judge(ai_config, ai_service)
    if why is not None:
        raise FeedNeedsAiError(device_id or "", why)


__all__ = ["FeedNeedsAiError", "feed_plans_gestures", "refuse_feed_without_judge", "why_no_feed_judge"]
