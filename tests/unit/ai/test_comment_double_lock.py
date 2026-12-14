"""A comment on a post goes through two locks, both seeing the post, and fails closed at each.

The first (`decide_comment`) decides whether the account comments the post and, on a refusal, whether
it is sexual content (`adult`: no gesture at all) or anything else (`other`: no comment only). The second
(`generate_smart_comment`) writes only after a yes, and may still refuse. No branch gives a comment that
did not pass both: a failed call, an unreadable answer or a provider never measured gives none.

The models are faked: each call is answered from a script by the model it was sent to.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import pytest

from taktik.core.ai import openrouter_policy as policy
from taktik.core.ai.comments.double_lock import (
    REFUSAL_ADULT,
    REFUSAL_OTHER,
    VERDICT_COMMENT,
    VERDICT_DECLINE,
    VERDICT_UNAVAILABLE,
    PostToJudge,
    post_needs_decision,
    read_decision,
)
from taktik.core.ai.providers.openrouter import AIService
from taktik.core.ai.spend import AI_SPEND_COMMENT, AI_SPEND_POST
from taktik.core.contract.shared import (
    COMMENT_SKIP_AI_REFUSAL,
    COMMENT_SKIP_DECISION_FAILED,
    COMMENT_SKIP_MISSING_CONTEXT,
    COMMENT_SKIP_MODELS_UNMEASURED,
    COMMENT_SKIP_POST_ADULT,
    COMMENT_SKIP_POST_DECLINED,
    COMMENT_SKIP_WRITER_DECLINED,
    COMMENT_SKIP_WRITER_FAILED,
)
from unit.ai_comment_models import DECISION_ADULT, DECISION_OTHER, DECISION_YES, block_texts, two_locks, written

CAPTION = "Nouvelle carte d'automne : tarte aux figues et noisettes torréfiées"
YES, NO_ADULT, NO_OTHER = DECISION_YES, DECISION_ADULT, DECISION_OTHER


def service(answers: Dict[str, Any], provider: str = "openrouter") -> tuple:
    return two_locks(answers.get(policy.MODEL_COMMENT_WRITING, written()),
                     decision_answer=answers.get(policy.MODEL_COMMENT_DECISION, YES), provider=provider)


def comment_on(ai: AIService, **kwargs: Any) -> Dict[str, Any]:
    kwargs.setdefault("post_screenshot_path", "post.png")
    kwargs.setdefault("post_caption", CAPTION)
    return ai.generate_smart_comment("someone", language="fr", app_language="fr", **kwargs)


def test_a_yes_of_the_first_lock_lets_the_second_write_both_seeing_the_post():
    ai, models = service({policy.MODEL_COMMENT_DECISION: YES, policy.MODEL_COMMENT_WRITING: written()})

    out = comment_on(ai)

    assert out["should_comment"] is True and out["skip_stage"] is None
    assert out["comment"] == "Cette tarte aux figues donne faim"
    assert models.models() == [policy.MODEL_COMMENT_DECISION, policy.MODEL_COMMENT_WRITING]
    decide, write = models.calls
    assert decide["image"] == write["image"] == "post.png"
    assert (decide["temperature"], decide["max_tokens"], decide["kind"]) == (0.2, 700, AI_SPEND_POST)
    assert (write["temperature"], write["max_tokens"], write["kind"]) == (0.9, 2500, AI_SPEND_COMMENT)
    assert out["decision"].verdict == VERDICT_COMMENT and out["decision"].post_language == "fr"
    assert out["cost_usd"] == pytest.approx(0.002)


@pytest.mark.parametrize("answer, stage, leaves", [
    (NO_ADULT, COMMENT_SKIP_POST_ADULT, True),
    (NO_OTHER, COMMENT_SKIP_POST_DECLINED, False),
])
def test_a_refusal_of_the_first_lock_writes_nothing_and_says_its_kind(answer, stage, leaves):
    ai, models = service({policy.MODEL_COMMENT_DECISION: answer, policy.MODEL_COMMENT_WRITING: written()})

    out = comment_on(ai)

    assert models.models() == [policy.MODEL_COMMENT_DECISION]
    assert out["success"] is True and out["should_comment"] is False and out["comment"] == ""
    assert out["skip_stage"] == stage
    assert out["decision"].leave_profile is leaves


@pytest.mark.parametrize("answer", [
    {"success": False, "error": "timeout after 45 s", "model": policy.MODEL_COMMENT_DECISION},
    "Sure! This post looks lovely.",
    '{"should_comment": "maybe"}',
])
def test_no_decision_from_the_first_lock_is_no_comment(answer):
    ai, models = service({policy.MODEL_COMMENT_DECISION: answer, policy.MODEL_COMMENT_WRITING: written()})

    out = comment_on(ai)

    assert models.models() == [policy.MODEL_COMMENT_DECISION]
    assert out["success"] is False and out["should_comment"] is False
    assert out["skip_stage"] == COMMENT_SKIP_DECISION_FAILED
    assert out["decision"].verdict == VERDICT_UNAVAILABLE


@pytest.mark.parametrize("answer, stage", [
    (written(should_comment=False, decision_reason="Rien de naturel à dire.", comment=""), COMMENT_SKIP_WRITER_DECLINED),
    ({"success": False, "error": "502 bad upstream"}, COMMENT_SKIP_WRITER_FAILED),
    ("Cette tarte aux figues donne faim", COMMENT_SKIP_WRITER_FAILED),
    ('{"should_comment": true, "comment": ""}', COMMENT_SKIP_WRITER_FAILED),
    (written(comment="I can't see the image, sorry"), COMMENT_SKIP_AI_REFUSAL),
])
def test_the_second_lock_may_still_give_no_comment(answer, stage):
    """A bare sentence was published as the comment before the second lock: it fails closed now."""
    ai, _models = service({policy.MODEL_COMMENT_DECISION: YES, policy.MODEL_COMMENT_WRITING: answer})

    out = comment_on(ai)

    assert out["should_comment"] is False and out["comment"] == ""
    assert out["skip_stage"] == stage


def test_a_provider_whose_comment_models_were_not_measured_writes_no_comment_and_pays_nothing():
    ai, models = service({}, provider="anthropic")

    out = comment_on(ai)

    assert ai.comment_models_measured is False
    assert models.calls == []
    assert out["skip_stage"] == COMMENT_SKIP_MODELS_UNMEASURED


def test_the_measured_provider_has_both_comment_models_measured():
    ai, _models = service({})
    assert ai.comment_models_measured is True
    assert (ai.model_comment_decision, ai.model_comment_writing) == (
        policy.MODEL_COMMENT_DECISION, policy.MODEL_COMMENT_WRITING)


def test_no_picture_of_the_post_is_no_decision_and_no_call():
    ai, models = service({policy.MODEL_COMMENT_DECISION: YES, policy.MODEL_COMMENT_WRITING: written()})

    out = comment_on(ai, post_screenshot_path=None)

    assert models.calls == []
    assert out["skip_stage"] == COMMENT_SKIP_MISSING_CONTEXT


def test_a_decision_already_taken_is_not_asked_again():
    """The walk of a profile's posts decides before any gesture and hands the decision to the comment."""
    ai, models = service({policy.MODEL_COMMENT_DECISION: YES, policy.MODEL_COMMENT_WRITING: written()})
    decision = ai.decide_comment(PostToJudge("post.png", caption=CAPTION, author="someone"))

    out = comment_on(ai, decision=decision)

    assert models.models() == [policy.MODEL_COMMENT_DECISION, policy.MODEL_COMMENT_WRITING]
    assert out["should_comment"] is True


def test_an_anchor_named_in_the_image_passes_as_it_is():
    ai, _models = service({
        policy.MODEL_COMMENT_DECISION: YES,
        policy.MODEL_COMMENT_WRITING: written(anchor="les figues coupées en deux", anchor_source="image",
                                              comment="Ces figues coupées en deux, quelle couleur"),
    })

    out = comment_on(ai, post_caption="")

    assert out["anchor_ok"] is True and out["used_safe_comment"] is False
    assert out["comment"] == "Ces figues coupées en deux, quelle couleur"


def test_an_anchor_said_from_the_caption_but_absent_from_it_publishes_the_safe_comment():
    ai, _models = service({
        policy.MODEL_COMMENT_DECISION: YES,
        policy.MODEL_COMMENT_WRITING: written(anchor="terrasse sur le toit", anchor_source="caption",
                                              comment="Cette terrasse sur le toit fait rêver"),
    })

    out = comment_on(ai)

    assert out["anchor_ok"] is False and out["used_safe_comment"] is True
    assert out["comment"] == "Belle lumière sur l'assiette"


def test_the_first_lock_answer_is_read_safely():
    assert read_decision(YES).verdict == VERDICT_COMMENT
    adult = read_decision(NO_ADULT)
    assert (adult.verdict, adult.refusal, adult.leave_profile) == (VERDICT_DECLINE, REFUSAL_ADULT, True)
    # A yes that names the adult kind is the refusal it names.
    contradictory = read_decision('{"should_comment": true, "refusal": "adult"}')
    assert contradictory.leave_profile is True
    # A refusal of no known kind is `other`: adult is never guessed.
    unknown = read_decision('{"should_comment": false, "refusal": "spicy"}')
    assert (unknown.verdict, unknown.refusal) == (VERDICT_DECLINE, REFUSAL_OTHER)
    assert read_decision("").verdict == VERDICT_UNAVAILABLE


def test_the_first_lock_says_the_kinds_of_refusal_and_asks_the_post_language():
    ai, models = service({policy.MODEL_COMMENT_DECISION: YES})
    ai.decide_comment(PostToJudge("post.png", caption=CAPTION, author="someone"),
                      account_persona={"niche": "pâtisserie", "displayName": "Atelier"})

    system = "".join(block_texts(models.calls[0]["system"]))
    assert '"adult"' in system and '"other"' in system and "post_language" in system
    assert "Swimwear at the beach" in system
    assert CAPTION in models.calls[0]["user"]


def test_the_first_lock_answers_the_measured_prompt_the_writer_answers_too():
    """The first lock was measured answering the writer's own prompt (the account's voice, the writing
    rules, the rules of a post not to comment), asked for its decision only. Given the rules of a post
    not to comment and the account's niche and audience alone, it declined 8 of 18 draws on posts any
    professional of the niche comments, and commented one of 22 it must not."""
    ai, models = service({policy.MODEL_COMMENT_DECISION: YES, policy.MODEL_COMMENT_WRITING: written()})
    comment_on(ai, account_persona={"niche": "pâtisserie", "displayName": "Atelier",
                                    "tonePersonality": "chaleureux", "targetAudience": "des pros"})

    decision, writer = (block_texts(call["system"]) for call in models.calls)
    assert decision[0] == writer[0]                    # the same stable half, voice and rules
    assert "You are commenting AS Atelier" in decision[0]
    assert '"refusal"' in decision[-1] and '"comment"' not in decision[-1]
    assert models.calls[0]["user"].endswith("Decide.")


def test_a_decision_is_taken_when_a_comment_is_planned_and_only_then():
    assert post_needs_decision(comment_planned=True) is True
    assert post_needs_decision(comment_planned=False) is False


def test_a_like_alone_asks_for_a_decision_in_the_feed_only():
    """The walk of a profile's posts likes without a judgement; the home feed judges before any gesture."""
    assert post_needs_decision(comment_planned=False, like_planned=True) is False
    assert post_needs_decision(comment_planned=False, like_planned=True, in_feed=True) is True
    assert post_needs_decision(comment_planned=True, like_planned=True, in_feed=True) is True
    assert post_needs_decision(comment_planned=False, like_planned=False, in_feed=True) is False


def test_the_decision_model_is_served_by_its_measured_backends_only():
    """Its bench ran on Darkbloom and Chutes: a call never lands on a backend nobody measured."""
    pinned = policy.PROVIDER_PREFERENCE_BY_MODEL[policy.MODEL_COMMENT_DECISION]
    assert pinned == {"order": ["darkbloom", "chutes"], "allow_fallbacks": False}
    assert policy.MODEL_COMMENT_WRITING not in policy.PROVIDER_PREFERENCE_BY_MODEL


def test_the_transport_sends_the_preference_of_the_model_called(monkeypatch):
    sent: List[dict] = []

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        @staticmethod
        def read():
            return json.dumps({"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                               "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.0}}).encode()

    def fake_urlopen(request, *_args, **_kwargs):
        sent.append(json.loads(request.data.decode("utf-8")))
        return _Response()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    ai = AIService(api_key="test-key")
    ai._call_model(policy.MODEL_COMMENT_DECISION, [], label="t")
    ai._call_model(policy.MODEL_COMMENT_WRITING, [], label="t")

    assert sent[0]["provider"] == {"order": ["darkbloom", "chutes"], "allow_fallbacks": False}
    assert sent[1]["provider"] == policy.PROVIDER_PREFERENCE
