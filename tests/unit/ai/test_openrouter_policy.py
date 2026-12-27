"""The OpenRouter request policy is declared once, in a file the desktop app can read.

The app used to carry its own copy of the models: its generation model stayed on
gemini-3-flash-preview for two weeks after the bot moved to qwen. The app's copy is now
generated from `openrouter_policy.py` (`npm run ai:policy`), which runs this file on its own:
it must stay free of imports, and the provider must read it rather than redeclare it.
"""

import ast
import runpy
from pathlib import Path

from taktik.core.ai import openrouter_policy as policy
from taktik.core.ai.providers import openrouter

POLICY_FILE = Path(policy.__file__)


def test_the_policy_file_runs_on_its_own():
    tree = ast.parse(POLICY_FILE.read_text(encoding="utf-8"))
    imports = [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
    assert imports == []
    values = runpy.run_path(str(POLICY_FILE))
    assert values["MODEL_GENERATION"] == policy.MODEL_GENERATION


def test_the_provider_reads_the_policy():
    assert openrouter.MODEL_GENERATION == policy.MODEL_GENERATION
    assert openrouter.MODEL_CLASSIFICATION == policy.MODEL_CLASSIFICATION
    assert openrouter.MODEL_ANALYSIS == policy.MODEL_ANALYSIS
    assert openrouter.RATE_LIMIT_BACKOFF_SECONDS == policy.RATE_LIMIT_BACKOFF_SECONDS
    assert openrouter.PROVIDER_PREFERENCE == policy.PROVIDER_PREFERENCE


def test_each_task_runs_on_the_model_its_measure_chose():
    """Qwen 4 replaced Particle-1 for the classification only (5 000 real profiles, 2026-12-13)."""
    assert policy.MODEL_CLASSIFICATION == "qwen/qwen4-35b-a3b"
    assert policy.MODEL_GENERATION == "qwen/qwen3.7-flash"
    assert policy.MODEL_DM == "openai/gpt-6-luna"
    assert policy.MODEL_ANALYSIS == "google/gemini-3.1-flash-lite"
    assert policy.ANTHROPIC_MODEL == policy.MODELS_BY_TASK[policy.TASK_CLASSIFICATION][policy.PROVIDER_ANTHROPIC]


def test_a_direct_message_has_its_own_model_at_each_provider():
    assert policy.TASK_DM in policy.AI_TASKS
    assert policy.MODELS_BY_TASK[policy.TASK_DM] == {
        policy.PROVIDER_OPENROUTER: policy.MODEL_DM,
        policy.PROVIDER_ANTHROPIC: policy.ANTHROPIC_MODEL,
    }
    assert policy.MODEL_STATUS_BY_TASK[policy.TASK_DM] == {
        policy.PROVIDER_OPENROUTER: policy.MODEL_MEASURED,
        policy.PROVIDER_ANTHROPIC: policy.MODEL_PROPOSED,
    }


def test_a_direct_message_goes_to_the_backend_it_was_measured_on_and_to_no_other():
    """A private message is somebody else's words: only a backend that keeps none of them reads it."""
    assert policy.PROVIDER_PREFERENCE_BY_MODEL[policy.MODEL_DM] == {
        "only": ["openai"], "data_collection": "deny", "zdr": True, "allow_fallbacks": False,
    }


def test_only_the_classification_at_openrouter_has_a_fallback():
    assert policy.FALLBACK_MODELS_BY_TASK == {
        policy.TASK_CLASSIFICATION: {policy.PROVIDER_OPENROUTER: "particle-ai/particle-1"},
    }
    assert policy.MODEL_CLASSIFICATION_FALLBACK != policy.MODEL_CLASSIFICATION


def test_a_pinned_model_serves_only_tasks_with_a_fallback_model_and_no_fallback_is_pinned():
    """A pin without a fallback model behind it would fail every call of a run the day its backends do.

    Except where a model nobody measured would write to a person: the two locks of a comment
    (`MEASURED_MODEL_REQUIRED_TASKS`) and a direct message. Their failure is a post left without comment or
    a message not written, never a run that fails."""
    never_moves = (*policy.MEASURED_MODEL_REQUIRED_TASKS, policy.TASK_DM)
    assert policy.MODEL_CLASSIFICATION in policy.PROVIDER_PREFERENCE_BY_MODEL
    for task, by_provider in policy.MODELS_BY_TASK.items():
        if task in never_moves:
            assert not policy.FALLBACK_MODELS_BY_TASK.get(task), task
            continue
        if by_provider[policy.PROVIDER_OPENROUTER] in policy.PROVIDER_PREFERENCE_BY_MODEL:
            assert policy.FALLBACK_MODELS_BY_TASK.get(task, {}).get(policy.PROVIDER_OPENROUTER), task
    fallbacks = {model for by_provider in policy.FALLBACK_MODELS_BY_TASK.values() for model in by_provider.values()}
    assert not fallbacks & set(policy.PROVIDER_PREFERENCE_BY_MODEL)


def test_only_transient_statuses_are_retried():
    assert 429 in policy.RETRYABLE_HTTP_STATUSES
    for status in (400, 401, 402, 404):
        assert status not in policy.RETRYABLE_HTTP_STATUSES
