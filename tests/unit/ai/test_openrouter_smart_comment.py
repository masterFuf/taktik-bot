"""generate_smart_comment returns the comment with WHY it was written, so the Agent card can show it.

The writer (the second lock, `ai/comments/double_lock.py`) answers one single-line JSON object; its
reading is robust to text around it, and fails closed on anything else: a bare sentence, or a JSON cut
short, is never published. Its prompt carries the date, the publish label and the account's recent
comments as counter-examples.
"""

import time as _time

from taktik.core.ai.comments.decisions import COMMENT_MAX_LENGTH
from taktik.core.ai.openrouter_policy import COMMENT_WRITING_MAX_TOKENS
from taktik.core.ai.providers.openrouter import AIService
from unit.ai_comment_models import two_locks, written


def _comment(ai, **kwargs):
    kwargs.setdefault("post_screenshot_path", "post.png")
    kwargs.setdefault("language", "fr")
    kwargs.setdefault("app_language", "fr")
    return ai.generate_smart_comment("x", post_caption="Une tarte aux figues de saison", **kwargs)


def test_parses_reasoning_and_comment_from_json():
    ai, _models = two_locks(written(reasoning="Le post annonce une tarte; je réagis à la saison.",
                                    comment="Cette tarte aux figues donne trop envie 🙌"))

    out = _comment(ai)

    assert out["success"] is True
    assert out["should_comment"] is True
    assert out["comment"] == "Cette tarte aux figues donne trop envie 🙌"
    assert "saison" in out["reasoning"]


def test_json_with_surrounding_text_is_still_parsed():
    ai, _models = two_locks("Sure!\n" + written(comment="love this tarte aux figues", reasoning="why")
                            + "\nHope that helps")

    out = _comment(ai, language="en", app_language="en")

    assert out["comment"] == "love this tarte aux figues"
    assert out["reasoning"] == "why"


def test_strips_wrapping_quotes():
    ai, _models = two_locks(written(comment='"Cette tarte aux figues donne faim"'))

    assert _comment(ai)["comment"] == "Cette tarte aux figues donne faim"


# The shape of a real answer of Sonnet 5.5 (model benchmark, 2026-10-25, post text replaced), cut
# by the 220-token ceiling the generator used to set: the JSON never closes, and the fallback
# published it whole.
CUT_ANSWER = (
    '{"should_comment": true, "anchor": "Qu\'est-ce qui vous manque le plus dans notre studio ?", '
    '"reasoning": "Je reagis a la question posee par le studio.", '
    '"comment": "Belle question, c\'est souvent le souffle partage a plusieurs qui manque le plus", '
    '"safe_comment": "Cette posture en avant sur le tapis, dans cette lumiere tamisee, a quelque'
)


def test_a_cut_json_answer_is_never_published():
    ai, _models = two_locks(CUT_ANSWER)

    out = _comment(ai)

    assert out["comment"] == ""
    assert out["should_comment"] is False


def test_both_writers_leave_room_for_a_verbose_model():
    # The comment writer reasons 300 tokens or more before answering, and cannot turn it off: under
    # 2 500 its answers came back cut and billed. The reply writer answers three fields, in 600.
    ai, models = two_locks()
    asked = []
    ai.text_completion = lambda *a, **k: asked.append(k["max_tokens"]) or {
        "success": True, "text": '{"should_reply": true, "reasoning": "r", "comment": "c"}',
        "model": "test/model", "cost_usd": 0.0}

    _comment(ai)
    ai.generate_comment_reply(comment_text="trop beau", username="x", language="fr")

    assert models.writer_call()["max_tokens"] == COMMENT_WRITING_MAX_TOKENS == 2500
    assert asked and min(asked) >= 600


# --- Temporal anchor + anti-tic blocks (prompt content) ---

def test_prompt_carries_todays_date_and_time_check():
    ai, models = two_locks()
    _comment(ai, language="en", app_language="en")
    today = _time.strftime("%Y-%m-%d")
    assert f"Today's date: {today}." in models.writer_system()
    assert "TIME CHECK" in models.writer_system()


def test_prompt_gives_the_writer_the_length_a_published_comment_is_held_to():
    """A comment longer than the limit is never published (`is_comment_refusal`): the writer is told that
    limit, both texts it writes, so that a good comment is not lost for its length alone."""
    ai, models = two_locks()
    _comment(ai, language="en", app_language="en")
    assert f"at most {COMMENT_MAX_LENGTH} characters" in models.writer_system()


def test_prompt_carries_publish_label_when_known():

    ai, models = two_locks()
    _comment(ai, language="en", app_language="en", post_published="il y a 20 heures")
    assert 'The post was published: "il y a 20 heures"' in models.writer_system()
    assert 'Published: "il y a 20 heures"' in models.writer_call()["user"]


def test_anti_tic_block_bans_repeated_openers_and_emoji():
    ai, models = two_locks()
    _comment(ai, recent_comments=[
        "Le rendu est incroyable ✨",
        "Le rendu est superbe ✨",
        "Magnifique ce cadrage 🌿",
    ])
    system = models.writer_system()
    assert "most recent published comments" in system
    assert '"le rendu"' in system          # opener seen twice -> explicitly banned
    assert "✨" in system                   # emoji seen twice -> explicitly banned
    assert '"magnifique ce"' not in system  # seen once -> not banned


def test_no_anti_tic_block_without_recent_comments():
    ai, models = two_locks()
    _comment(ai, language="en", app_language="en")
    assert "most recent published comments" not in models.writer_system()


def test_reply_prompt_also_gets_temporal_and_recent(monkeypatch):
    captured = {}
    svc = object.__new__(AIService)
    svc.ipc = None
    svc.model_generation = "test/model-generation"

    def fake_completion(system_prompt, user_prompt, **k):
        captured["system"] = "".join(block.get("text", "") for block in system_prompt)
        return {"success": True, "text": '{"should_reply": true, "reasoning": "r", "comment": "c"}',
                "model": "test/model", "cost_usd": 0.0}

    monkeypatch.setattr(svc, "text_completion", fake_completion)
    svc.generate_comment_reply(
        comment_text="On se voit là-bas ?", username="x", language="fr", app_language="fr",
        recent_comments=["Trop hâte d'y être 🔥", "Trop hâte de tester 🔥"],
    )
    assert "Today's date:" in captured["system"]
    assert "🔥" in captured["system"]
