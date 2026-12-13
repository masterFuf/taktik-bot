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
    assert policy.MODEL_ANALYSIS == "google/gemini-3.1-flash-lite"
    assert policy.ANTHROPIC_MODEL == policy.MODELS_BY_TASK[policy.TASK_CLASSIFICATION][policy.PROVIDER_ANTHROPIC]


def test_only_the_classification_at_openrouter_has_a_fallback():
    assert policy.FALLBACK_MODELS_BY_TASK == {
        policy.TASK_CLASSIFICATION: {policy.PROVIDER_OPENROUTER: "particle-ai/particle-1"},
    }
    assert policy.MODEL_CLASSIFICATION_FALLBACK != policy.MODEL_CLASSIFICATION


def test_a_pinned_model_serves_only_tasks_with_a_fallback_model_and_no_fallback_is_pinned():
    """A pin without a fallback model behind it would fail every call of a run the day its backends do.

    Except for a task that runs on its measured model or not at all (`MEASURED_MODEL_REQUIRED_TASKS`, the
    two locks of a comment): a fallback would be a model nobody measured for it, and its failure is a post
    left without comment, never a run that fails."""
    assert policy.MODEL_CLASSIFICATION in policy.PROVIDER_PREFERENCE_BY_MODEL
    for task, by_provider in policy.MODELS_BY_TASK.items():
        if task in policy.MEASURED_MODEL_REQUIRED_TASKS:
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
