"""A classification is a pair of the taxonomy, or the profile stays unclassified and says so.

With an injected taxonomy the classifier chooses a category, then one of THAT category's sub-niches.
Measured on 5 000 real profiles on 2026-12-13, Qwen 4 answered a pair the taxonomy does not hold 61
times (an invented label, or a real label under the wrong category), and the pair was stored as
answered. The rule held here: a pair outside the taxonomy is asked once more, with the list; a second
miss leaves the profile unclassified, told on its card and in the log, never put in a default
category. The category's spellings and synonyms are read by the existing resolver, not refused.

The provider is a scripted transport: what each call answers, in order, and what each call sent.
"""

import json

import pytest
from loguru import logger

from taktik.core.ai.openrouter_policy import PROVIDER_OPENROUTER
from taktik.core.ai.providers.openrouter import AIService
from taktik.core.ai.providers.transport import COST_BILLED

TAXONOMY = {
    "beauty_wellness": ["Beauty Salons & Institutes", "Nail Art & Manicure"],
    "visual_media": ["Portrait Photography", "Wedding & Event Photo-Video"],
    "business_marketing": ["Beauty Business Coaching & Training", "Digital Marketing & SEO"],
}


def _answer(category, niche):
    return {"niche_category": category, "niche": niche, "summary": "", "gender": "female"}


class _ScriptedProvider:
    """A provider that answers each call with the next scripted classification, and keeps what was sent."""

    provider = PROVIDER_OPENROUTER
    label = "Scripted"

    def __init__(self, *answers, cost=0.0001):
        self.answers = list(answers)
        self.cost = cost
        self.sent = []

    def complete(self, call):
        self.sent.append(call)
        answer = self.answers.pop(0)
        return {"success": True, "text": answer if isinstance(answer, str) else json.dumps(answer), "model": call.model, "provider": PROVIDER_OPENROUTER,
                "cost_usd": self.cost, "cost_basis": COST_BILLED, "tokens": {"prompt": 10, "completion": 5, "cached": 0},
                "finish_reason": "stop"}

    def user_text(self, index):
        """The text of the user message of call `index` (the image beside it is left out)."""
        content = self.sent[index].messages[-1]["content"]
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))


class _Card:
    """The IPC of a run, as far as a profile's card goes."""

    def __init__(self):
        self.done = []
        self.errors = []

    def ai_profile_analyzing(self, *_args, **_kwargs):
        pass

    def ai_profile_analyzed(self, **fields):
        self.done.append(fields)

    def ai_error(self, message, _username=None):
        self.errors.append(message)

    def ai_spend(self, *_args, **_kwargs):
        pass


@pytest.fixture
def shot(tmp_path):
    from PIL import Image

    path = tmp_path / "profile.png"
    Image.new("RGB", (40, 80), (30, 30, 30)).save(path)
    return str(path)


@pytest.fixture
def warnings():
    captured = []
    handler = logger.add(lambda message: captured.append(str(message)), level="WARNING")
    yield captured
    logger.remove(handler)


def _classify(provider, shot, card=None, taxonomy=TAXONOMY):
    service = AIService(api_key="test-key", ipc=card, niche_taxonomy=taxonomy)
    service.transport = provider
    return service.classify_profile_niche(username="someone", screenshot_path=shot)


def test_a_pair_of_the_taxonomy_is_kept_in_one_call(shot):
    provider = _ScriptedProvider(_answer("visual_media", "Portrait Photography"))
    card = _Card()

    result = _classify(provider, shot, card)

    assert len(provider.sent) == 1
    assert result["success"] is True
    assert (result["classification"]["niche_category"], result["classification"]["niche"]) == (
        "visual_media", "Portrait Photography")
    assert len(card.done) == 1 and card.errors == []


def test_a_pair_outside_the_taxonomy_is_asked_once_more_with_the_list_then_kept(shot, warnings):
    provider = _ScriptedProvider(_answer("visual_media", "Sport Photography"),
                                 _answer("visual_media", "Portrait Photography"))
    card = _Card()

    result = _classify(provider, shot, card)

    assert len(provider.sent) == 2
    retry = provider.user_text(1)
    assert "Sport Photography" in retry, "the second ask says which pair was refused"
    for category, labels in TAXONOMY.items():
        assert category in retry
        for label in labels:
            assert label in retry, f"the second ask gives the list again: {label} is missing"
    assert result["success"] is True
    assert result["classification"]["niche"] == "Portrait Photography"
    # Both calls were paid: the card and the result carry both.
    assert result["cost_usd"] == pytest.approx(0.0002)
    assert len(card.done) == 1 and card.done[0]["cost_usd"] == pytest.approx(0.0002)
    assert any("Sport Photography" in line for line in warnings)


def test_two_answers_outside_the_taxonomy_leave_the_profile_unclassified_and_say_it(shot, warnings):
    provider = _ScriptedProvider(_answer("visual_media", "Sport Photography"),
                                 _answer("photography_and_sport", "Sport Photography"))
    card = _Card()

    result = _classify(provider, shot, card)

    assert len(provider.sent) == 2, "one second ask, never a third"
    assert result["success"] is False
    assert result.get("classification") is None, "no category by default: nothing to store"
    assert result["unclassified"] is True
    assert "taxonomy" in result["error"]
    assert result["cost_usd"] == pytest.approx(0.0002)
    assert card.done == [], "no card says it was classified"
    assert card.errors == [result["error"]], "the card says it was not"
    assert any("unclassified" in line for line in warnings)


def test_a_second_ask_that_answers_nothing_usable_leaves_the_profile_unclassified(shot):
    """The second ask can fail like any call: the profile stays unclassified, the first pair is not kept."""
    provider = _ScriptedProvider(_answer("visual_media", "Sport Photography"), "no json here", "no json here")
    card = _Card()

    result = _classify(provider, shot, card)

    assert result["success"] is False and result["unclassified"] is True
    assert result.get("classification") is None
    assert "no usable answer" in result["error"]
    assert card.done == [] and card.errors == [result["error"]]


def test_a_sub_niche_of_another_category_is_not_a_pair(shot):
    """The commonest miss of the bench: a real label, under the wrong category. Asked again, not moved."""
    provider = _ScriptedProvider(_answer("beauty_wellness", "Beauty Business Coaching & Training"),
                                 _answer("business_marketing", "Beauty Business Coaching & Training"))

    result = _classify(provider, shot)

    assert len(provider.sent) == 2
    assert result["classification"]["niche_category"] == "business_marketing"


@pytest.mark.parametrize("category, niche", [
    ("Beauty & Wellness", "Nail Art & Manicure"),
    ("beauty", "  nail art & manicure "),
])
def test_a_spelling_or_synonym_of_the_pair_is_resolved_not_asked_again(shot, category, niche):
    provider = _ScriptedProvider(_answer(category, niche))

    result = _classify(provider, shot)

    assert len(provider.sent) == 1
    assert (result["classification"]["niche_category"], result["classification"]["niche"]) == (
        "beauty_wellness", "Nail Art & Manicure"), "stored as the taxonomy writes it"


def test_the_standalone_bot_without_a_taxonomy_keeps_a_free_label(shot):
    """The open-source bot owns no taxonomy: nothing to check a pair against, the answer stands."""
    provider = _ScriptedProvider(_answer("travel", "Lighthouse Hopping"))

    result = _classify(provider, shot, taxonomy=None)

    assert len(provider.sent) == 1
    assert result["success"] is True
    assert result["classification"]["niche"] == "Lighthouse Hopping"


def _system_text(call):
    """The system message of a call, its cached and variable parts together."""
    content = call.messages[0]["content"]
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content if isinstance(part, dict))


def test_with_a_taxonomy_the_prompt_asks_for_a_listed_sub_niche_and_invites_no_free_label(shot):
    """A label outside the list is refused: a prompt that still invited one would pay for a second ask."""
    provider = _ScriptedProvider(_answer("visual_media", "Portrait Photography"))

    _classify(provider, shot)

    system = _system_text(provider.sent[0])
    assert "copied exactly" in system
    assert AIService._FREE_LABEL_EXAMPLES not in system


def test_without_a_taxonomy_the_prompt_still_invites_a_free_label(shot):
    provider = _ScriptedProvider(_answer("travel", "Lighthouse Hopping"))

    _classify(provider, shot, taxonomy=None)

    assert AIService._FREE_LABEL_EXAMPLES in _system_text(provider.sent[0])


@pytest.mark.parametrize("taxonomy", [TAXONOMY, None], ids=["taxonomy", "standalone"])
def test_a_readable_activity_wins_over_the_personal_life_catch_all_in_the_cached_prompt(shot, taxonomy):
    """Qwen 4 put 828 profiles of 5 000 in the personal-life catch-all against 474 for Particle-1, many
    of them with a trade or a practice readable on the screenshot. The prompt says which wins, in the
    cached prefix (the same for every call), and names no sub-niche of the app's taxonomy."""
    provider = _ScriptedProvider(_answer("visual_media", "Portrait Photography"))

    _classify(provider, shot, taxonomy=taxonomy)

    cached = provider.sent[0].messages[0]["content"][0]["text"]
    assert "even when the account looks personal" in cached
    assert "Personal Blog & Daily Life" not in cached
