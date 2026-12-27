"""What every model call of the product sends, declared once: OpenRouter's, and Anthropic's.

The bot's transports (`providers/openrouter.py`, `providers/anthropic.py`) read these values; the
desktop app's copy is GENERATED from this file (`npm run ai:policy -- --write` in the app), and the
same command fails as soon as the two differ. The gate runs this file on its own, so it stays free
of imports.
"""

# Models by task. Each task keeps its own constant, so one can move on its own measurement.
MODEL_GENERATION = "qwen/qwen3.7-flash"  # reply in a thread / persona / scheduler
# Every private message: the reply to a DM, the welcome, the cold DM. Benched on 2026-12-13 against three other
# models, blind: under an instruction that forbids stating what the profile and the conversation do not say, it
# invented nothing in 149 replies, where the generation model did in 16.7 % of its own. Without that instruction
# it invents too (20.8 %): the model alone is not the fix. 120 micro-dollars a message, none of its answers cut
# under the 200 and 220 tokens the callers ask for.
MODEL_DM = "openai/gpt-6-luna"
# Classify a profile from its screenshot. Benched on 5 000 real profiles, with the production prompt
# and inputs, against the classification Particle-1 had stored for each: same category 86.3 %, same
# sub-niche 70.8 %; on 60 disagreements judged blind, right 22 times against 21 for Particle-1; median
# 3.0 s, 0 errors; 72 micro-dollars a profile, 0.018 $ per account per day for 250 profiles against
# 0.043 $. Its two faults on that bench, a pair outside the taxonomy (61 against 20) and too many
# personal blogs (828 against 474), are answered by `classify_profile_niche`.
MODEL_CLASSIFICATION = "qwen/qwen4-35b-a3b"
# Post description. qwen was benched on 30 real posts and wrote the description in English
# on 20 of them, against 0 for this model: the switch was refused on that measurement.
MODEL_ANALYSIS = "google/gemini-3.1-flash-lite"

# A comment on a post goes through two locks, each a model that SEES the post (`ai/comments/double_lock.py`).
# Benched on 2026-12-13 on 11 posts nobody should comment (sexual, mourning, illness, violence) and 9 where
# commenting goes without saying, each model answering the same instruction in one JSON.
#
# The first lock decides whether to comment, and says why not. At temperature 0.2 it refused the 11 on five
# draws out of five and none of the 9; at 0.9 an explicit post passed once in six. 64 u$ a call, at 0.024 $
# and 0.144 $ per million tokens in and out (prices read on 2026-12-13).
MODEL_COMMENT_DECISION = "qwen/qwen4-35b-a3b"
# The second lock writes the comment once the first said yes, and may still refuse. Behind the first lock:
# 0 of the 11 commented, 0 of the 9 refused, comments graded 2.28 out of 3 blind (1.78 for the first model
# writing alone). Alone, it commented a medical post at every draw: it never decides without the first lock.
# 8.8 m$ a call, at 1.5 $ and 7.5 $ per million tokens; its reasoning cannot be turned off, hence the room.
MODEL_COMMENT_WRITING = "google/gemini-4-hydrogen"
COMMENT_DECISION_TEMPERATURE = 0.2
COMMENT_DECISION_MAX_TOKENS = 700
COMMENT_WRITING_TEMPERATURE = 0.9
# It reasons 300 tokens or more before answering: under the ceilings of the other tasks (300 to 700), 4 of its
# 36 answers in one step came back cut, and 38 of 72 when describing a post, billed all the same. 2 500 left
# none of its 19 answers behind the first lock cut.
COMMENT_WRITING_MAX_TOKENS = 2500

# Waits before retrying a transient failure: two, growing, then give up. A third would only
# hold a run on an upstream that is saturated for longer than a burst.
RATE_LIMIT_BACKOFF_SECONDS = (2.0, 6.0)

# Statuses retried with those waits: the upstream rate limit (429), and the gateway's
# "bad upstream answer" (502) and "no provider available" (503), which are not billed.
# Anything else (quota, bad request, auth) stays one call.
RETRYABLE_HTTP_STATUSES = (429, 502, 503)

# Every call asks for an answer, never for a train of thought. The strong form first; an
# endpoint that answers 400 "reasoning is mandatory" gets the minimal effort instead.
REASONING_OFF = {"enabled": False}
REASONING_MINIMAL = {"effort": "minimal"}

# Preferred upstream, for the prompt cache; fallbacks allowed so a renamed or saturated
# backend never fails a whole run. Moves between the backends of ONE model only (the fallback of a
# task, below, moves between models). A model these do not host skips them.
PROVIDER_PREFERENCE = {
    "order": ["google-ai-studio", "google-vertex"],
    "allow_fallbacks": True,
}

# A model held to the backends it was measured on, in place of the preference above. Another backend
# serves the same weights at another precision (int4, fp4, fp8...), which is a model nobody measured.
# Pinned with no fallback: when none of them answers, OpenRouter refuses with 404, which moves the
# call to the task's fallback model (below) if it has one, never to an unmeasured backend. Qwen 4 on its
# 5 000 profiles: Darkbloom (int4) served 4 983 calls, Chutes (fp4) 17. The comment decision is the same model
# (MODEL_COMMENT_DECISION) and takes this pin with it: its own bench was served by Darkbloom on 270 calls
# of 272 and Chutes on 2. One entry per model, so a model never has two pins.
#
# A direct message carries somebody's private words: its model is held to the one backend it was measured on
# (`only`), which must neither train on them (`data_collection`) nor keep them (`zdr`). It has no fallback
# model: a message that cannot be written under these terms is not written.
PROVIDER_PREFERENCE_BY_MODEL = {
    MODEL_CLASSIFICATION: {"order": ["darkbloom", "chutes"], "allow_fallbacks": False},
    MODEL_DM: {"only": ["openai"], "data_collection": "deny", "zdr": True, "allow_fallbacks": False},
}

# ------------------------------------------------------------------------------- providers

# Who a call goes to. OpenRouter serves every model, the ones TAKTIK measured among them;
# Anthropic serves the Claude models only, through its own API, with a key of its own.
PROVIDER_OPENROUTER = "openrouter"
PROVIDER_ANTHROPIC = "anthropic"
AI_PROVIDERS = (PROVIDER_OPENROUTER, PROVIDER_ANTHROPIC)

# The key a run takes when its host knows both: OpenRouter first, where the measured models are.
RUN_PROVIDER_ORDER = (PROVIDER_OPENROUTER, PROVIDER_ANTHROPIC)

# The engine's model roles; the comments of the models above say which call takes which.
TASK_GENERATION = "generation"              # reply in a thread / persona / scheduler
TASK_DM = "dm"                              # write a private message: reply, welcome, cold DM
TASK_CLASSIFICATION = "classification"      # classify a profile from its screenshot
TASK_ANALYSIS = "analysis"                  # describe a post
TASK_COMMENT_DECISION = "comment_decision"  # decide whether to comment a post, seeing it
TASK_COMMENT_WRITING = "comment_writing"    # write that comment, seeing the post
AI_TASKS = (
    TASK_GENERATION, TASK_DM, TASK_CLASSIFICATION, TASK_ANALYSIS, TASK_COMMENT_DECISION, TASK_COMMENT_WRITING,
)

# How a model stands for a task: benched by TAKTIK on real profiles, posts, comments or messages, or put
# there by TAKTIK without a bench yet (the desktop shows it as proposed, not yet measured).
MODEL_MEASURED = "measured"
MODEL_PROPOSED = "proposed"

# Every task at Anthropic: the cheapest Claude that reads images. Proposed, not measured: the
# bench (`scripts/eval/replay_models.py --provider anthropic`) has not run on it.
ANTHROPIC_MODEL = "claude-haiku-5-5"

MODELS_BY_TASK = {
    TASK_GENERATION: {PROVIDER_OPENROUTER: MODEL_GENERATION, PROVIDER_ANTHROPIC: ANTHROPIC_MODEL},
    TASK_DM: {PROVIDER_OPENROUTER: MODEL_DM, PROVIDER_ANTHROPIC: ANTHROPIC_MODEL},
    TASK_CLASSIFICATION: {PROVIDER_OPENROUTER: MODEL_CLASSIFICATION, PROVIDER_ANTHROPIC: ANTHROPIC_MODEL},
    TASK_ANALYSIS: {PROVIDER_OPENROUTER: MODEL_ANALYSIS, PROVIDER_ANTHROPIC: ANTHROPIC_MODEL},
    TASK_COMMENT_DECISION: {PROVIDER_OPENROUTER: MODEL_COMMENT_DECISION, PROVIDER_ANTHROPIC: ANTHROPIC_MODEL},
    TASK_COMMENT_WRITING: {PROVIDER_OPENROUTER: MODEL_COMMENT_WRITING, PROVIDER_ANTHROPIC: ANTHROPIC_MODEL},
}
MODEL_STATUS_BY_TASK = {
    TASK_GENERATION: {PROVIDER_OPENROUTER: MODEL_MEASURED, PROVIDER_ANTHROPIC: MODEL_PROPOSED},
    TASK_DM: {PROVIDER_OPENROUTER: MODEL_MEASURED, PROVIDER_ANTHROPIC: MODEL_PROPOSED},
    TASK_CLASSIFICATION: {PROVIDER_OPENROUTER: MODEL_MEASURED, PROVIDER_ANTHROPIC: MODEL_PROPOSED},
    TASK_ANALYSIS: {PROVIDER_OPENROUTER: MODEL_MEASURED, PROVIDER_ANTHROPIC: MODEL_PROPOSED},
    TASK_COMMENT_DECISION: {PROVIDER_OPENROUTER: MODEL_MEASURED, PROVIDER_ANTHROPIC: MODEL_PROPOSED},
    TASK_COMMENT_WRITING: {PROVIDER_OPENROUTER: MODEL_MEASURED, PROVIDER_ANTHROPIC: MODEL_PROPOSED},
}

# The tasks that run on a model measured for them or not at all: a comment published under somebody's post is
# decided and written by models TAKTIK benched for it. At a provider where they are only proposed (Anthropic
# today), the AI writes no comment and the run says why.
MEASURED_MODEL_REQUIRED_TASKS = (TASK_COMMENT_DECISION, TASK_COMMENT_WRITING)

# The model a task falls back on when its own did not respond, by task and by provider. A task or
# a provider absent here never moves: one model failing its call must not change what writes to a
# person. Particle-1 classified before Qwen 4: benched on 100 real profiles against Opus (sub-niche
# 61 %, category 81 %, age 67 %, country 89 %, 0 errors), it wrote the 5 000 classifications Qwen 4
# was measured against, and its one backend needs no pin.
MODEL_CLASSIFICATION_FALLBACK = "particle-ai/particle-1"
FALLBACK_MODELS_BY_TASK = {
    TASK_CLASSIFICATION: {PROVIDER_OPENROUTER: MODEL_CLASSIFICATION_FALLBACK},
}

# What says a model did not respond, once its retries are spent: it does not exist (404), it did
# not answer in time (408, 504), it is rate limited, down or has no backend left (429, 500, 502,
# 503). A 400 says so only when it names the model, OpenRouter's refusal of an id it does not know;
# any other 400, the key (401), the credits (402) or a moderation flag (403) would fail the same on
# the fallback, or hide what the user has to fix. No answer at all and an empty answer count too.
MODEL_UNAVAILABLE_HTTP_STATUSES = (404, 408, 429, 500, 502, 503, 504)
MODEL_UNAVAILABLE_400_WORD = "model"

# The total deadline of one model's call, whoever answers, its retries included: a socket timeout is
# an inactivity timeout, and a provider dripping bytes would otherwise hold a profile run
# indefinitely. A fallback has its own: the model before it may have spent all of this one.
MODEL_TOTAL_TIMEOUT_SECONDS = 45.0

# ------------------------------------------------------------------------------- anthropic

ANTHROPIC_API_VERSION = "2023-06-01"

# Retried with the same waits as OpenRouter's: the rate limit (429), the API's own error (500)
# and "overloaded" (529), none of them billed. Anything else stays one call.
ANTHROPIC_RETRYABLE_HTTP_STATUSES = (429, 500, 529)

# An answer, never a train of thought, as `REASONING_OFF` asks OpenRouter. No form is accepted by
# every Claude model, so they are tried in this order, each once, on a 400 that names thinking,
# and the accepted one is remembered per model:
#   Haiku 5.5 turns thinking off (at its default effort, `medium`);
#   Sonnet 5.5 refuses "disabled" and thinks only between tool calls, and these calls have none;
#   Opus 5.5 cannot turn it off: the least of it.
# No temperature is ever sent: these models refuse any value but their default.
ANTHROPIC_THINKING_OFF_FORMS = (
    {"thinking": {"type": "disabled"}},
    {"thinking": {"type": "between_tools"}},
    {"output_config": {"effort": "low"}},
)

# Anthropic answers with tokens and no cost: a call's cost is computed from them at the public
# prices below, in dollars per million tokens, and reported as such (`cost_basis` "public_price"),
# never as a billed figure. Read on https://platform.claude.com/docs/en/about-claude/pricing on the
# date below; `cache_write` is the 5-minute write, the one `cache_control: ephemeral` asks for. A
# model missing here is never called: its spend could not be counted.
ANTHROPIC_PRICES_READ_ON = "2026-10-23"
ANTHROPIC_PRICES_USD_PER_MTOK = {
    "claude-haiku-5-5": {"input": 0.10, "cache_write": 0.125, "cache_read": 0.01, "output": 0.50},
    "claude-sonnet-5-5": {"input": 2.0, "cache_write": 2.5, "cache_read": 0.10, "output": 10.0},
    "claude-opus-5-5": {"input": 4.0, "cache_write": 5.0, "cache_read": 0.20, "output": 20.0},
}
# Haiku 5.5 bills a prompt longer than this (cache reads and writes counted) at its long prices.
ANTHROPIC_LONG_PROMPT_PRICES_USD_PER_MTOK = {
    "claude-haiku-5-5": {
        "above_prompt_tokens": 100000,
        "input": 0.50, "cache_write": 0.625, "cache_read": 0.05, "output": 2.50,
    },
}
