"""The DM generators reach OpenRouter through the provider, never on their own.

The Instagram Cold DM and the TikTok DM outreach used to build their own
`urlopen` request. Their cost never reached `ai_spend`, the session's only cost
ledger, and the provider's rate-limit retry did not cover them. They now
call `build_ai_service(...).text_completion`, which goes through `_call_model`. Same prompt,
same temperature, same token budget, same 30 s socket timeout. Their model is the one of the direct
messages (`TASK_DM`), held to the backend it was measured on.
"""

import io
import json
import urllib.error
import urllib.request

import pytest

from taktik.core.ai.credential import AICredential
from taktik.core.ai.openrouter_policy import MODEL_DM, PROVIDER_PREFERENCE_BY_MODEL
from taktik.core.ai.providers import openrouter as provider
from unit.paths import CORE

# The prompts, to the accent: the first L2 repair of the night was precisely these strings.
COLD_DM_SYSTEM = """Tu es un expert en cold outreach Instagram. Tu génères des messages directs personnalisés, naturels et engageants.

Règles:
- Message court (1-3 phrases max)
- Ton amical et professionnel
- Pas de spam, pas de messages génériques
- Adapte le message au contexte donné
- Ne mentionne jamais que tu es une IA
- Réponds UNIQUEMENT avec le texte du message, rien d'autre"""

COLD_DM_USER = """Génère un message de prospection Instagram pour @lea.

Instructions spécifiques:
Parle de sa boulangerie

Le message doit être unique et personnalisé. Réponds uniquement avec le texte du message."""

TIKTOK_SYSTEM = (
    "Tu es un expert en cold outreach TikTok. Tu génères des messages directs "
    "personnalisés, naturels et engageants.\n\n"
    "Règles:\n"
    "- Message court (1-3 phrases max)\n"
    "- Ton amical et adapté à TikTok\n"
    "- Pas de spam, pas de messages génériques\n"
    "- Adapte le message au contexte donné\n"
    "- Ne mentionne jamais que tu es une IA\n"
    "- Réponds UNIQUEMENT avec le texte du message, rien d'autre"
)

TIKTOK_USER = (
    "Génère un message de prospection TikTok pour @tom.\n\n"
    "Instructions spécifiques:\nTalk about skate\n\n"
    "Le message doit être unique et personnalisé. Réponds uniquement avec le texte du message."
)


class _RecordingIpc:
    def __init__(self):
        self.spend = []

    def ai_spend(self, cost_usd, model=None, label=None, kind="other"):
        self.spend.append({"cost_usd": cost_usd, "model": model, "label": label, "kind": kind})


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return json.dumps(self._payload).encode()


#: What the payload readers hand the generators: an OpenRouter key.
KEY = AICredential(provider="openrouter", api_key="key")


def _answer(text, cost=0.00021):
    return {
        "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
        "model": MODEL_DM,
        "usage": {"prompt_tokens": 120, "completion_tokens": 20, "cost": cost},
    }


@pytest.fixture
def http(monkeypatch):
    """Record every request the provider sends; answer from a queue (a payload or an exception)."""
    calls = []
    answers = []

    def fake_urlopen(request, timeout=None, **_kw):
        calls.append({"url": request.full_url, "body": json.loads(request.data.decode("utf-8")),
                      "timeout": timeout})
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return _Resp(answer)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(provider.time, "sleep", lambda _s: None)
    return calls, answers


def _rate_limited():
    return urllib.error.HTTPError(provider.OPENROUTER_API_URL, 429, "Too Many Requests", {},
                                  io.BytesIO(b'{"error": "Please retry shortly"}'))


# ---------------------------------------------------------------- Instagram Cold DM


def test_cold_dm_goes_through_the_provider_and_reports_its_cost(http):
    from taktik.core.social_media.instagram.workflows.cold_dm.ai import generate_ai_message

    calls, answers = http
    answers.append(_answer('"Salut Lea, ton dernier post m\'a fait sourire !"'))
    ipc = _RecordingIpc()

    message = generate_ai_message("lea", "Parle de sa boulangerie", KEY, ipc=ipc)

    assert message == "Salut Lea, ton dernier post m'a fait sourire !"
    assert len(calls) == 1
    body = calls[0]["body"]
    assert calls[0]["url"] == provider.OPENROUTER_API_URL
    assert calls[0]["timeout"] == 30
    assert body["model"] == MODEL_DM
    assert body["temperature"] == 0.8
    assert body["max_tokens"] == 200
    assert body["messages"] == [
        {"role": "system", "content": COLD_DM_SYSTEM},
        {"role": "user", "content": COLD_DM_USER},
    ]
    # What the provider adds, on purpose: reasoning off (a reasoning model left on its default
    # spends the whole 200-token budget thinking and answers nothing), and the cost breakdown.
    assert body["reasoning"] == {"enabled": False}
    assert body["usage"] == {"include": True}
    assert ipc.spend == [{"cost_usd": 0.00021, "model": MODEL_DM,
                          "label": "cold_dm @lea", "kind": "dm"}]


def test_cold_dm_retries_a_rate_limit_instead_of_dropping_the_message(http):
    from taktik.core.social_media.instagram.workflows.cold_dm.ai import generate_ai_message

    calls, answers = http
    answers.extend([_rate_limited(), _answer("Bonjour !")])

    assert generate_ai_message("lea", "x", KEY, ipc=_RecordingIpc()) == "Bonjour !"
    assert len(calls) == 2


def test_cold_dm_returns_empty_on_failure_so_the_recipient_is_skipped(http):
    from taktik.core.social_media.instagram.workflows.cold_dm.ai import generate_ai_message

    _calls, answers = http
    answers.append(urllib.error.HTTPError(provider.OPENROUTER_API_URL, 500, "boom", {},
                                          io.BytesIO(b"server error")))

    assert generate_ai_message("lea", "x", KEY, ipc=_RecordingIpc()) == ""


# ---------------------------------------------------------------- TikTok DM outreach


def test_tiktok_outreach_goes_through_the_provider_and_reports_its_cost(http):
    from taktik.core.social_media.tiktok.workflows.cold_dm.outreach_message import (
        generate_outreach_message,
    )

    calls, answers = http
    answers.append(_answer('"Hello from TikTok"'))
    ipc = _RecordingIpc()

    assert generate_outreach_message("tom", "Talk about skate", KEY, ipc=ipc) == "Hello from TikTok"
    body = calls[0]["body"]
    assert calls[0]["timeout"] == 30
    assert body["model"] == MODEL_DM
    assert body["temperature"] == 0.8
    assert body["max_tokens"] == 200
    assert body["messages"] == [
        {"role": "system", "content": TIKTOK_SYSTEM},
        {"role": "user", "content": TIKTOK_USER},
    ]
    assert ipc.spend[0]["kind"] == "dm"
    assert ipc.spend[0]["label"] == "tiktok_dm_outreach @tom"


def test_tiktok_outreach_retries_a_rate_limit_instead_of_falling_back(http):
    """A 429 used to send the recipient the static list instead of the AI message."""
    from taktik.core.social_media.tiktok.workflows.cold_dm.outreach_message import (
        generate_outreach_message,
    )

    calls, answers = http
    answers.extend([_rate_limited(), _answer("Hello again")])
    ipc = _RecordingIpc()

    assert generate_outreach_message("tom", "x", KEY, ipc=ipc) == "Hello again"
    assert len(calls) == 2
    # Only the answered call was billed, so only it is reported.
    assert [entry["label"] for entry in ipc.spend] == ["tiktok_dm_outreach @tom"]


def test_tiktok_outreach_returns_empty_on_failure(http):
    from taktik.core.social_media.tiktok.workflows.cold_dm.outreach_message import (
        generate_outreach_message,
    )

    _calls, answers = http
    answers.append(RuntimeError("network down"))

    assert generate_outreach_message("tom", "x", KEY, ipc=_RecordingIpc()) == ""


# ---------------------------------------------------------------- who reads the message


@pytest.mark.parametrize("generate", ["instagram", "tiktok"])
def test_a_dm_goes_to_its_measured_backend_and_never_to_another_model(http, generate):
    """404 is OpenRouter's answer when no backend fits the pin: nothing was sent, and nothing else is tried."""
    from taktik.core.social_media.instagram.workflows.cold_dm.ai import generate_ai_message
    from taktik.core.social_media.tiktok.workflows.cold_dm.outreach_message import generate_outreach_message

    calls, answers = http
    answers.extend([
        urllib.error.HTTPError(provider.OPENROUTER_API_URL, 404, "no endpoint", {}, io.BytesIO(b"no endpoint")),
        _answer("never read"),
    ])
    write = generate_ai_message if generate == "instagram" else generate_outreach_message

    assert write("lea", "x", KEY, ipc=_RecordingIpc()) == ""
    assert [call["body"]["model"] for call in calls] == [MODEL_DM]
    assert calls[0]["body"]["provider"] == PROVIDER_PREFERENCE_BY_MODEL[MODEL_DM]


# ---------------------------------------------------------------- one door


def test_no_module_calls_openrouter_outside_the_provider():
    """The provider is the only place that builds an OpenRouter request."""
    offenders = []
    for root in ("taktik", "bridges"):
        for path in (CORE / root).rglob("*.py"):
            if path.name == "openrouter.py" and path.parent.name == "providers":
                continue
            text = path.read_text(encoding="utf-8-sig")
            if "openrouter.ai/api" in text or ("urlopen" in text and "OPENROUTER" in text):
                offenders.append(str(path.relative_to(CORE)))
    assert offenders == []


def test_no_module_calls_anthropic_outside_its_transport():
    """The Anthropic transport is the only place that builds an Anthropic request."""
    offenders = []
    for root in ("taktik", "bridges"):
        for path in (CORE / root).rglob("*.py"):
            if path.name == "anthropic.py" and path.parent.name == "providers":
                continue
            if "api.anthropic.com" in path.read_text(encoding="utf-8-sig"):
                offenders.append(str(path.relative_to(CORE)))
    assert offenders == []


# ---------------------------------------------------------------- an Anthropic key


@pytest.mark.parametrize("generate", ["instagram", "tiktok"])
def test_an_anthropic_key_writes_the_dm_with_claude_through_the_messages_api(http, generate):
    """The run's key is Anthropic's: the DM is written by the policy's Claude model, at Anthropic,
    never by the OpenRouter model sent to the wrong provider."""
    from taktik.core.ai.openrouter_policy import ANTHROPIC_MODEL
    from taktik.core.ai.providers.anthropic import ANTHROPIC_API_URL
    from taktik.core.social_media.instagram.workflows.cold_dm.ai import generate_ai_message
    from taktik.core.social_media.tiktok.workflows.cold_dm.outreach_message import generate_outreach_message

    calls, answers = http
    answers.append({"model": ANTHROPIC_MODEL, "content": [{"type": "text", "text": "Salut !"}],
                    "stop_reason": "end_turn", "usage": {"input_tokens": 300, "output_tokens": 12}})
    spent = []

    class _Ipc:
        def ai_spend(self, cost_usd, **fields):
            spent.append(fields)

    credential = AICredential(provider="anthropic", api_key="sk-ant-api03-" + "z" * 40)
    if generate == "instagram":
        assert generate_ai_message("lea", "x", credential, ipc=_Ipc()) == "Salut !"
    else:
        assert generate_outreach_message("tom", "x", credential, ipc=_Ipc()) == "Salut !"

    assert calls[0]["url"] == ANTHROPIC_API_URL
    assert calls[0]["body"]["model"] == ANTHROPIC_MODEL
    assert spent[0]["provider"] == "anthropic" and spent[0]["kind"] == "dm"
