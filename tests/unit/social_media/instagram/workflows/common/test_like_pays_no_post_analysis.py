"""A like pays for no reading of the post that nobody reads.

The `postAnalysis` hook wrapped `LikeOrchestration.like_current_post`: before each like it cropped a
screenshot and paid the vision model for a description (`ai.analyze_post`) that no code read. Its
answer went nowhere, and its events reached the Agent panel with no author, so the app could not
even file the picture. The hook and its setting are gone (2026-12-13); a plan saved before still
carries `postAnalysis: true`, and that key must arm nothing.
"""

import pytest

from taktik.core.social_media.instagram.services.like.orchestration import (
    LikeOrchestration,
)
from taktik.core.social_media.instagram.workflows.automation.post_url.workflow import (
    PostUrlBusiness,
)
from taktik.core.social_media.instagram.workflows.common.ai_hooks import install_instagram_ai_hooks


class _Device:
    def screenshot(self):
        raise AssertionError("no screenshot is taken before a like")

    def xpath(self, _selector):
        raise AssertionError("no selector is read before a like")


class _AI:
    def __init__(self):
        self.analyses = 0

    def analyze_post(self, **_kwargs):
        self.analyses += 1
        return {"success": True, "description": "a post"}


@pytest.mark.parametrize("ai_config", [
    {"postAnalysis": True, "smartComments": False},  # a plan saved before the setting left
    {"smartComments": False},
])
def test_the_ai_hooks_leave_the_like_as_it_is(monkeypatch, ai_config):
    def plain_like(self, record_as=None):
        return True

    monkeypatch.setattr(LikeOrchestration, "like_current_post", plain_like)
    monkeypatch.setattr(PostUrlBusiness, "in_thread_reply_writer", None, raising=False)
    ai = _AI()

    install_instagram_ai_hooks(ai=ai, ai_config=ai_config, device=_Device())

    assert LikeOrchestration.like_current_post is plain_like
    assert LikeOrchestration.like_current_post(object(), record_as="author_one") is True
    assert ai.analyses == 0
