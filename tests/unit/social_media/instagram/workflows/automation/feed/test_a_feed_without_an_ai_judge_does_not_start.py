"""A feed run that would like posts and whose AI cannot judge them is refused before the phone is touched.

The Feed likes and comments only a post the first lock judged. Without a judge (the AI off, the comment models
not measured at its provider) it would browse and give no gesture: the run does not start, and says why with a
code the app translates (`FEED_NEEDS_AI`, an expected refusal, not a crash). The judge comes with the AI, its
comments on or off. A feed that plans no gesture on its posts needs no judge, and every other workflow starts as
before.
"""

import types

import pytest

from taktik.core.contract.error_codes import BRIDGE_ERROR_PHRASES, BRIDGE_REFUSAL_CODES
from taktik.core.shared.diagnostics.run_halt import RunRefused
from taktik.core.social_media.instagram.workflows.automation.agent_handler import run_instagram_automation
from taktik.core.social_media.instagram.workflows.automation.feed.judgement import FeedNeedsAiError
from taktik.core.social_media.instagram.workflows.common.startup import InstagramRunPhone


class _Automation:
    def __init__(self, _device_manager):
        pass

    def run_workflow(self):
        pass

    def final_stats(self):
        return {}


def _service(measured=True):
    return types.SimpleNamespace(provider="openrouter", comment_models_measured=measured)


def _launch(payload, service=None):
    """Launch the run; returns the phones connected (none when refused) and the hooks installed."""
    connected, hooked = [], []
    run_instagram_automation(
        payload,
        connect=lambda package: connected.append(package) or InstagramRunPhone(device_manager=None),
        instagram_ai_service=(lambda _config: service) if service is not None else None,
        workflow_factory=_Automation,
        runtime_setup=lambda **_kwargs: None,
        ai_hook_installer=lambda **kwargs: hooked.append(kwargs["ai"]),
    )
    return connected, hooked


def _feed(ai=None, **probabilities):
    return {"workflowType": "feed", "deviceId": "", "limits": {"maxProfiles": 8},
            "probabilities": {"like": 70, "comment": 5, **probabilities}, "ai": ai or {}}


_AI_ON = {"enabled": True, "smartComments": True}


@pytest.mark.parametrize("ai, service, why", [
    ({}, None, "the AI is off"),
    (_AI_ON, _service(measured=False), "not measured at openrouter"),
])
def test_a_feed_whose_ai_cannot_judge_is_refused_before_the_phone(ai, service, why):
    with pytest.raises(FeedNeedsAiError) as refused:
        _launch(_feed(ai), service)

    assert why in str(refused.value)
    assert isinstance(refused.value, RunRefused) and refused.value.error_code == "FEED_NEEDS_AI"


def test_a_refused_feed_never_connects_the_phone():
    connected = []
    with pytest.raises(FeedNeedsAiError):
        run_instagram_automation(_feed(), connect=lambda package: connected.append(package),
                                 workflow_factory=_Automation, runtime_setup=lambda **_kwargs: None)
    assert connected == []


@pytest.mark.parametrize("ai", [_AI_ON, {"enabled": True, "smartComments": False}])
def test_a_feed_with_a_judge_starts_and_gets_its_hooks(ai):
    """The AI on is the judge, its comments on or off: only the AI writing of a comment needs them."""
    service = _service()
    connected, hooked = _launch(_feed(ai), service)

    assert connected and hooked == [service]


@pytest.mark.parametrize("payload", [
    _feed(like=0),
    {**_feed(), "feed": {"followSuggestions": True, "suggestionsOnly": True}},
    {"workflowType": "hashtags", "target": "an_invented_tag", "deviceId": ""},
])
def test_a_run_that_likes_no_feed_post_needs_no_judge(payload):
    connected, hooked = _launch(payload)

    assert connected and hooked == []


def test_the_refusal_is_a_code_the_app_translates_and_files_no_crash():
    assert BRIDGE_ERROR_PHRASES["FEED_NEEDS_AI"] == "errorFeedNeedsAi"
    assert "FEED_NEEDS_AI" in BRIDGE_REFUSAL_CODES
