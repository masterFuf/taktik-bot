"""The two comment models of the AI service, faked, for the tests of a comment on a post.

A comment goes through two locks that both see the post (`taktik/core/ai/comments/double_lock.py`):
`two_locks(writer_answer)` builds a real `AIService` whose vision calls are answered by a script, by
the model each call is sent to, and keeps what each call asked. The first lock says yes unless told
otherwise. Invented texts only.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from taktik.core.ai.openrouter_policy import MODEL_COMMENT_DECISION, MODEL_COMMENT_WRITING
from taktik.core.ai.providers.openrouter import AIService

#: The first lock's yes, and its two kinds of refusal.
DECISION_YES = json.dumps({"should_comment": True, "refusal": "", "post_language": "fr",
                           "decision_reason": "Un plat de saison."})
DECISION_ADULT = json.dumps({"should_comment": False, "refusal": "adult", "post_language": "",
                             "decision_reason": "Contenu sexuel."})
DECISION_OTHER = json.dumps({"should_comment": False, "refusal": "other", "post_language": "fr",
                             "decision_reason": "Un hommage à un défunt."})


def written(**fields: Any) -> str:
    """An answer of the second lock that writes, with `fields` replaced."""
    answer = {"should_comment": True, "decision_reason": "ok", "anchor": "tarte aux figues",
              "anchor_source": "caption", "reasoning": "La tarte.", "comment": "Cette tarte aux figues donne faim",
              "safe_comment": "Belle lumière sur l'assiette"}
    answer.update(fields)
    return json.dumps(answer, ensure_ascii=False)


class FakeModels:
    """Answers each vision call by the model it is sent to (a text, or a whole answer dict)."""

    def __init__(self, answers: Dict[str, Any]):
        self.answers = answers
        self.calls: List[Dict[str, Any]] = []

    def __call__(self, system_prompt, user_prompt, image_path, **kwargs):
        self.calls.append({"system": system_prompt, "user": user_prompt, "image": image_path, **kwargs})
        answer = self.answers[kwargs["model"]]
        if isinstance(answer, dict):
            return answer
        return {"success": True, "text": answer, "model": kwargs["model"], "provider": "openrouter",
                "cost_usd": 0.001}

    def models(self) -> List[str]:
        return [call["model"] for call in self.calls]

    def writer_call(self) -> Dict[str, Any]:
        return next(call for call in self.calls if call["model"] == MODEL_COMMENT_WRITING)

    def writer_system(self) -> str:
        """The second lock's system prompt, its two cache halves joined."""
        return "".join(block_texts(self.writer_call()["system"]))


def block_texts(system_prompt: Any) -> List[str]:
    """A system prompt as the texts of its blocks: one for a plain string, two for the cache halves."""
    if isinstance(system_prompt, str):
        return [system_prompt]
    return [block.get("text", "") for block in system_prompt]


def two_locks(writer_answer: Any = None, *, decision_answer: Any = DECISION_YES,
              provider: str = "openrouter", ipc: Any = None) -> Tuple[AIService, FakeModels]:
    """A real AI service on `provider`, its two comment models answered by `decision_answer` then
    `writer_answer` (`written()` when not given)."""
    key = "sk-ant-api03-" + "k" * 40 if provider == "anthropic" else "test-key"
    ai = AIService(api_key=key, ipc=ipc, provider=provider)
    models = FakeModels({MODEL_COMMENT_DECISION: decision_answer,
                         MODEL_COMMENT_WRITING: written() if writer_answer is None else writer_answer})
    ai.vision_completion = models
    return ai, models
