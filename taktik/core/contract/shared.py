"""Pieces of the contract every bridge shares: the IP rotation, the status, error, log, session and
AI lines, the step telemetry."""

from __future__ import annotations

from .error_codes import BRIDGE_ERROR_CODE
from typing import Any, Optional

from .schema import HOST, OPERATOR, AiRequest, Event, Field, ListOf, MapOf, OneOf, Shape
from .stop_reasons import TIKTOK_COMPLETION_REASON

#: `BaseStatsManager.profiles_visited`, said once for every line that carries it (the automation's
#: counters, the bench's): a profile that passed the filters counts, acted on or not.
PROFILES_VISITED = "Profiles that passed the filters, acted on or not."

# The codes of a profile a run could not open, said once for both platforms: Instagram's
# `profile_skipped` reason and its cold DM's outcome, TikTok's `skip_<code>` action. Each platform keeps
# its own type of navigation failure and says it with one of them.
#: The answered search lists the account nowhere: the account is not found.
PROFILE_NOT_FOUND = "not_found"
#: The search was still loading when its wait ended (network): nothing is known of the account.
PROFILE_SEARCH_SLOW = "search_slow"
#: No profile of the handle opened for another reason (not reached, row not tapped, another profile).
PROFILE_NAVIGATION_FAILED = "navigation_failed"
PROFILE_NOT_OPENED_CODE = OneOf(
    (PROFILE_NOT_FOUND, PROFILE_SEARCH_SLOW, PROFILE_NAVIGATION_FAILED),
    name="ProfileNotOpenedCode",
    doc="Why a run could not open a profile: the answered search lists it nowhere, the search did not load "
        "in time, or another reason.",
)

# What a person did under a post, as the scraping tells it (`reaction_seen`).
REACTION_LIKE = "like"
REACTION_COMMENT = "comment"
REACTION_KIND = OneOf(
    (REACTION_LIKE, REACTION_COMMENT), name="ReactionKind", doc="What a person did under a post.")

#: `enforce_pre_session_ip_rotation` (`bridges/common/network.py`), before the session.
NETWORK_RESET = Shape(
    name="BridgeNetworkReset",
    doc="Rotate the phone's IP before the run; a requested rotation that did not happen stops it.",
    fields=(
        Field("enabled", "bool", "Rotate before the run.", default=False),
        Field(
            "method",
            OneOf(("data", "airplane", "airplane_cell")),
            "How: mobile data off and on, airplane mode, or airplane mode for the cell radio only.",
            default="data",
        ),
    ),
)


def network_reset_field() -> Field:
    return Field("networkReset", NETWORK_RESET, "Pre-session IP rotation: a setting of the desktop app, done by "
                 "the bridge; a CLI run never rotates the IP.")


def device_field(key: str, *aliases: str) -> Field:
    return Field(key, "string", "The adb serial of the phone.", required=True, aliases=aliases, by=HOST)


def ai_credential_fields(provider_key: str, api_key_key: str, *, provider_aliases: tuple = (),
                         key_aliases: tuple = (), openrouter_key_names: tuple = (), attr: Optional[str] = None,
                         provider_attr: Optional[str] = None, key_attr: Optional[str] = None,
                         key_default: Any = "", provider_default: Any = "openrouter", **kwargs) -> tuple:
    """The provider and the key a run calls the AI with, injected by the host (`ai/credential.py`).

    The old names of the key (`openrouterApiKey`...) are aliases of the key, read only when the
    provider is OpenRouter: they never held anything else. `attr`: where the reader keeps the
    credential (its `.provider` and `.api_key`); `provider_attr` and `key_attr`: where it keeps the
    two apart instead (a config dict that is serialised keeps no object)."""
    old_names = ", ".join(f"`{name}`" for name in openrouter_key_names)
    return (
        Field(provider_key, OneOf(AI_PROVIDERS), "Who the key belongs to: OpenRouter (every model, the measured "
              "ones) or Anthropic (the Claude models only); injected by the host.", default=provider_default,
              aliases=provider_aliases, attr=provider_attr or (f"{attr}.provider" if attr else None), by=HOST, **kwargs),
        Field(api_key_key, "string", "The key the AI calls with, the provider's; injected by the host."
              + (f" {old_names}: an OpenRouter key, read when the provider is OpenRouter." if old_names else ""),
              default=key_default, aliases=(*key_aliases, *openrouter_key_names),
              attr=key_attr or (f"{attr}.api_key" if attr else None), by=HOST, **kwargs),
    )


#: How the workflows that can use the AI ask for it (`WorkflowContract.ai_request`, read by
#: `contract/ai_request.py`): the run's `ai` block switched on, its messages written by an AI, or every run.
AI_REQUEST_BLOCK = AiRequest(when={"ai.enabled": True})
AI_REQUEST_MESSAGES = AiRequest(when={"messageMode": "ai"})
AI_REQUEST_ALWAYS = AiRequest()


#: The one reading of the clone a run starts, Instagram and TikTok alike.
PACKAGE_READER = "taktik.core.kernel.handler_params:package_name_from_payload"


def instagram_package_field(doc: str = "An Instagram clone's package, run instead of Instagram; absent: the "
                                       "installed Instagram.", by: str = OPERATOR) -> Field:
    """The clone an Instagram run starts: read by its launcher, which hands it to the host's connection.
    `by`: HOST when the host writes it in the bridge's file (the scraping's)."""
    return Field("packageName", "string", doc, aliases=("package_name",), by=by,
                 reader=PACKAGE_READER)


#: `IPC.status`, or `send_message("status", ...)` when a run says why it ended.
STATUS_EVENT = Event(
    "status",
    doc="Where the run is.",
    fields=(
        Field("status", "string", "starting, running, completed..."),
        Field("message", "string", "The same, for a person."),
        Field(
            "completion_reason",
            TIKTOK_COMPLETION_REASON,
            "Why a run ended on its own (`action_blocked`, `feed_stuck`...); only TikTok bridges send it.",
            optional=True,
        ),
        Field(
            "reason_params",
            MapOf("json"),
            "The values of the sentence of `completion_reason` (`count`, `limit`, `error`...), as Instagram's "
            "`session_stop` names them; empty when the sentence names none.",
            optional=True,
        ),
        Field(
            "confirmed",
            "bool",
            "On `completed`: whether the phone showed the end of the upload; false, it was shared and nothing "
            "proved its end. Only the Instagram publication sends it.",
            optional=True,
        ),
    ),
)

#: Why a run failed or was refused, as a code the app translates: on the `error` line, and on the last line
#: of a bridge the app follows by that line (the DM inbox, the scraping, the notifications).
ERROR_CODE_FIELD = Field("error_code", BRIDGE_ERROR_CODE, "A code the app translates: one of `error_codes.py`.",
                         optional=True)

#: `IPC.error` / `send_error`.
ERROR_EVENT = Event(
    "error",
    doc="The run failed or was refused.",
    fields=(
        Field("error", "string", "What went wrong, for a person."),
        ERROR_CODE_FIELD,
        Field("traceback", "string", "Diagnostic context for a crash report.", optional=True),
    ),
)


#: `IPC.log` / `send_log`, a line for the run's log view.
LOG_EVENT = Event(
    "log",
    doc="A line for the run's log view.",
    fields=(
        Field("level", "string", "debug, info, warning, error..."),
        Field("message", "string", "The line."),
    ),
)


#: `IPC.session_start` (`bridges/common/ipc.py`), or the same line printed by the Instagram
#: automation (`workflow_helpers.py`): the run's `sessions` row. One field on every bridge.
SESSION_START_EVENT = Event("session_start", doc="The run's `sessions` row, as soon as it is opened.", fields=(
    Field("session_id", "int", "The row's id: the app writes the run's AI spend into it."),
))


#: `emit_step` (`taktik/core/shared/telemetry`), through the sink each bridge configures.
STEP_METRIC_EVENT = Event(
    "step_metric",
    doc="One atomic gesture or decision (`emit_step`), for the step telemetry.",
    fields=(
        Field("category", "string", "`tap`, `scroll`, `keystroke`, `follower_decision`..."),
        Field("action", "string", "A finer label.", nullable=True),
        Field("target", "string", "What it acted on.", nullable=True),
        Field("detail", "json", "Its structured payload."),
        Field("ts", "number", "When, epoch seconds."),
    ),
)


#: The AI providers and the two ways a cost is known, as `openrouter_policy.AI_PROVIDERS` and
#: `providers/transport.py` spell them (the contract imports nothing; a test holds them equal).
AI_PROVIDERS = ("openrouter", "anthropic")
AI_SPEND_COST_BASES = ("billed", "public_price")

#: `IPC.ai_spend` (`bridges/common/ipc_ai.py`), one line per paid model call.
AI_SPEND_EVENT = Event(
    "ai_spend",
    doc="The cost of one paid model call, the session's only cost source.",
    fields=(
        Field("cost_usd", "number", "What the call cost."),
        Field("kind", "string", "What it was paid for: one of `AI_SPEND_KINDS` (`taktik/core/ai/spend.py`)."),
        Field("workflow_type", "string", "The family of the run."),
        Field("model", "string", "The model that served the call.", optional=True),
        Field("label", "string", "Free text for a person (a username).", optional=True),
        Field("provider", OneOf(AI_PROVIDERS), "Who answered; absent: OpenRouter.", optional=True),
        Field("cost_basis", OneOf(AI_SPEND_COST_BASES),
              "How `cost_usd` is known: billed by the provider, or computed from the tokens at the "
              "public prices of the policy (Anthropic gives no cost); absent: billed.", optional=True),
    ),
)


#: `perform_network_reset` (`bridges/common/network.py`), when a rotation was asked for.
NETWORK_RESET_COMPLETE_EVENT = Event(
    "network_reset_complete",
    doc="The pre-session IP rotation, verified.",
    fields=(
        Field("old_ip", "string", "The IP before, or `unknown`."),
        Field("new_ip", "string", "The IP after, or `unknown`."),
        Field("method", OneOf(("data", "airplane", "airplane_cell")), "How it rotated."),
        Field("success", "bool", "The IP did not stay the same and the commands took effect."),
        Field("ip_changed", "bool", "Both IPs were read and differ."),
        Field("verdict", OneOf(("verified", "unchanged", "unverifiable")), "What the rotation proved."),
        Field("attempts", "int", "Rotations tried."),
        Field("reason", "string", "The same, for a person."),
    ),
)

# The AI cards (`AIIpcMixin`, `bridges/common/ipc_ai.py`), whatever bridge runs the AI service.

AI_PROFILE_START_EVENT = Event("ai_profile_start", doc="The AI starts qualifying a profile.", fields=(
    Field("username", "string", "The profile."),
    Field("target_username", "string", "The same."),
    Field("prompt", "string", "What is asked, in English.", nullable=True),
    Field("model", "string", "The model asked.", nullable=True),
    Field("workflow_type", "string", "The family of the run."),
    Field("image", "string", "The picture sent to the model.", optional=True),
    Field("avatar_url", "string", "The profile's picture.", optional=True),
    Field("prompt_key", "string", "A key the app translates the prompt with.", optional=True),
))

AI_PROFILE_DONE_EVENT = Event("ai_profile_done", doc="The AI qualified a profile.", fields=(
    Field("username", "string", "The profile."),
    Field("target_username", "string", "The same."),
    Field("result", "string", "The verdict, for a person."),
    Field("duration_ms", "int", "How long the model took; absent from a copy for the base.", optional=True),
    Field("model", "string", "The model that answered; absent from a copy for the base.", nullable=True,
          optional=True),
    Field("provider", "string", "Who served it; absent from a copy for the base.", nullable=True, optional=True),
    Field("workflow_type", "string", "The family of the run."),
    Field("platform", "string", "The profile's platform, on a TikTok copy for the base (`tiktok`).",
          optional=True),
    Field("event_id", "string", "Pairs it with its start.", optional=True),
    Field("cost_usd", "number", "What the call cost.", optional=True),
    Field("classification", "json", "The qualification, as the model gave it.", optional=True),
    Field("screenshot", "string", "The picture the model read.", optional=True),
    Field("persist_only", "bool", "A copy for the base only: not counted again.", optional=True),
))

AI_SCREENSHOT_START_EVENT = Event("ai_screenshot_start", doc="The AI starts reading a post.", fields=(
    Field("target_username", "string", "The post's author, if known.", nullable=True),
    Field("prompt", "string", "What is asked, in English.", nullable=True),
    Field("model", "string", "The model asked.", nullable=True),
    Field("workflow_type", "string", "The family of the run."),
    Field("image", "string", "The picture sent to the model.", optional=True),
    Field("prompt_key", "string", "A key the app translates the prompt with.", optional=True),
))

AI_SCREENSHOT_DONE_EVENT = Event("ai_screenshot_done", doc="The AI described a post.", fields=(
    Field("target_username", "string", "The post's author, if known.", nullable=True),
    Field("result", "string", "The description."),
    Field("duration_ms", "int", "How long the model took."),
    Field("model", "string", "The model that answered.", nullable=True),
    Field("provider", "string", "Who served it.", nullable=True),
    Field("workflow_type", "string", "The family of the run."),
    Field("cost_usd", "number", "What the call cost.", optional=True),
    Field("screenshot", "string", "The picture the model read.", optional=True),
))

AI_COMMENT_START_EVENT = Event("ai_comment_start", doc="The AI starts writing a comment.", fields=(
    Field("target_username", "string", "The post's author."),
    Field("prompt", "string", "What is asked, in English.", nullable=True),
    Field("model", "string", "The model asked.", nullable=True),
    Field("workflow_type", "string", "The family of the run."),
    Field("prompt_key", "string", "A key the app translates the prompt with.", optional=True),
))

AI_COMMENT_DONE_EVENT = Event("ai_comment_done", doc="The AI wrote a comment.", fields=(
    Field("target_username", "string", "The post's author."),
    Field("comment", "string", "The comment."),
    Field("result", "string", "The same."),
    Field("duration_ms", "int", "How long the model took."),
    Field("model", "string", "The model that answered.", nullable=True),
    Field("provider", "string", "Who served it.", nullable=True),
    Field("workflow_type", "string", "The family of the run."),
    Field("cost_usd", "number", "What the call cost.", optional=True),
    Field("reasoning", "string", "Why this comment.", optional=True),
    Field("post_description", "string", "What the AI saw in the post.", optional=True),
    Field("post_caption", "string", "The author's caption.", optional=True),
    Field("screenshot", "string", "The post sent to the model.", optional=True),
))

AI_ERROR_EVENT = Event("ai_error", doc="An AI call failed.", fields=(
    Field("error", "string", "What went wrong."),
    Field("target_username", "string", "The profile, if one.", nullable=True),
    Field("workflow_type", "string", "The family of the run."),
))

#: Every line of the AI service, in the order a card goes through them.
AI_EVENTS = (
    AI_PROFILE_START_EVENT,
    AI_PROFILE_DONE_EVENT,
    AI_SCREENSHOT_START_EVENT,
    AI_SCREENSHOT_DONE_EVENT,
    AI_COMMENT_START_EVENT,
    AI_COMMENT_DONE_EVENT,
    AI_ERROR_EVENT,
    AI_SPEND_EVENT,
)


# The terms an account keeps away from (« termes exclus » of its frame), declared once for the workflows
# that act on profiles and posts. The operator sets two lists in the account's frame and the app sends them
# with the run (`excludedTerms`): the profile terms leave out a profile whose handle, name or bio holds one,
# with no gesture at all; the post terms leave out a post whose caption holds one, with neither like nor
# comment, its author staying a target. The rule on data lives in
# `taktik/core/shared/filtering/excluded_terms.py`; here, the payload block, the reasons a profile or a post
# is left out, where a term was found, and the line that says each one.

#: A profile left out: a profile term in its handle, its name or its bio. A post of it is left out too.
EXCLUDED_TERM = "excluded_term"
#: A post left out: a post term in its caption.
POST_EXCLUDED_TERM = "post_excluded_term"
#: A post left out: the account has post terms and its caption could not be read.
POST_CAPTION_UNREAD = "post_caption_unread"

EXCLUDED_TERM_REASON = OneOf(
    (EXCLUDED_TERM, POST_EXCLUDED_TERM, POST_CAPTION_UNREAD),
    name="ExcludedTermReason",
    doc="Why a profile or a post is left out for the account's excluded terms.",
)

#: Where a term was found: the keys of the profile filter's vocabulary, and a post's caption.
USERNAME = "username"
FULL_NAME = "full_name"
BIOGRAPHY = "biography"
CAPTION = "caption"

EXCLUDED_TERM_PLACE = OneOf(
    (USERNAME, FULL_NAME, BIOGRAPHY, CAPTION),
    name="ExcludedTermPlace",
    doc="Where an excluded term was found: the handle, the name, the bio, a post's caption.",
)

EXCLUDED_TERMS = Shape(
    name="ExcludedTerms",
    doc="The account's excluded terms, from its frame. A term is compared case and accents aside: in a "
        "handle anywhere (`prenomzorvak` holds zorvak), in a name, a bio or a caption at the start of a word "
        "(zorvak catches zorvakshop, not superzorvak).",
    fields=(
        Field("profileTerms", ListOf("string"), "A profile whose handle, name or bio holds one gets no gesture "
              "(no like, follow, comment, story nor DM), and its posts no like nor comment.", default=()),
        Field("postTerms", ListOf("string"), "A post whose caption holds one gets no like nor comment; its "
              "author stays a target. Given, every caption is read before a like or a comment, and a post "
              "whose caption cannot be read is left out.", default=()),
    ),
)

_READER = "taktik.core.shared.filtering.excluded_terms:excluded_terms_from_payload"


def excluded_terms_field(doc: str, **kwargs) -> Field:
    """The `excludedTerms` setting of a workflow, filled by the host from the account's frame."""
    return Field("excludedTerms", EXCLUDED_TERMS, doc, by=HOST, via=_READER, **kwargs)


TERM_EXCLUSION_EVENT = Event(
    "term_exclusion",
    doc="A profile or a post left out for the account's excluded terms: the reason, who, the term, where.",
    fields=(
        Field("reason", EXCLUDED_TERM_REASON, "Why."),
        Field("username", "string", "The profile left out, or the post's author; null when it was not read.",
              nullable=True),
        Field("term", "string", "The term found, as the frame declares it; null for `post_caption_unread`.",
              nullable=True),
        Field("place", EXCLUDED_TERM_PLACE, "Where it was found; null for `post_caption_unread`.", nullable=True),
    ),
)


# Why the AI wrote no comment on a post: the `stage` of the `comment_skip` action (`instagram_action`), said
# once for the bot that emits it and the app that says it. In the order a post meets them: what is read of
# the post, the first lock (`ai/comments/double_lock.py`), the second, and the text written.
#: The account's excluded terms leave the post out.
COMMENT_SKIP_EXCLUDED_TERMS = "excluded_terms"
#: No post framed to show the models, or neither picture nor caption to judge.
COMMENT_SKIP_MISSING_CONTEXT = "missing_context"
#: The caption is written in a language the account does not comment in.
COMMENT_SKIP_CAPTION_LANGUAGE = "caption_language"
#: No caption to tell, and the first lock reads the post in a language the account does not comment in.
COMMENT_SKIP_POST_LANGUAGE = "post_language"
#: The first lock refused: sexual content. In a profile's posts, the post gets no like and the profile is left.
COMMENT_SKIP_POST_ADULT = "post_adult"
#: The first lock refused, for any other reason (mourning, illness, outside the niche...).
COMMENT_SKIP_POST_DECLINED = "post_declined"
#: The first lock gave no decision (failed call, timeout, unreadable answer): no comment on a post not judged.
COMMENT_SKIP_DECISION_FAILED = "decision_failed"
#: The provider's models were never measured on comments (an Anthropic key alone): no comment by AI.
COMMENT_SKIP_MODELS_UNMEASURED = "models_unmeasured"
#: The post on screen is no longer the one the first lock judged.
COMMENT_SKIP_POST_CHANGED = "post_changed"
#: The second lock refused to write.
COMMENT_SKIP_WRITER_DECLINED = "writer_declined"
#: The second lock gave nothing usable (failed call, timeout, unreadable answer).
COMMENT_SKIP_WRITER_FAILED = "writer_failed"
#: The comment came back in another language than the one asked.
COMMENT_SKIP_COMMENT_LANGUAGE = "comment_language"
#: The comment is an apology of the model rather than a comment.
COMMENT_SKIP_AI_REFUSAL = "ai_refusal"

COMMENT_SKIP_STAGE = OneOf(
    (
        COMMENT_SKIP_EXCLUDED_TERMS, COMMENT_SKIP_MISSING_CONTEXT, COMMENT_SKIP_CAPTION_LANGUAGE,
        COMMENT_SKIP_POST_LANGUAGE, COMMENT_SKIP_POST_ADULT, COMMENT_SKIP_POST_DECLINED,
        COMMENT_SKIP_DECISION_FAILED, COMMENT_SKIP_MODELS_UNMEASURED, COMMENT_SKIP_POST_CHANGED,
        COMMENT_SKIP_WRITER_DECLINED, COMMENT_SKIP_WRITER_FAILED, COMMENT_SKIP_COMMENT_LANGUAGE,
        COMMENT_SKIP_AI_REFUSAL,
    ),
    name="CommentSkipStage",
    doc="Why the AI wrote no comment on a post: the `stage` of a `comment_skip` action.",
)

#: The filter reason of a profile left for a post of sexual content (`COMMENT_SKIP_POST_ADULT`), stored like
#: any filter reason: the next pass says the profile is already filtered, and why.
PROFILE_LEFT_ADULT_CONTENT = "adult_content"

PROFILE_LEFT_REASON = OneOf(
    (PROFILE_LEFT_ADULT_CONTENT,),
    name="ProfileLeftReason",
    doc="Why the walk of a profile's posts left it before any gesture on a post: the reason of its `filter` "
        "action and of its filtered row.",
)


__all__ = [
    "AI_COMMENT_DONE_EVENT",
    "AI_COMMENT_START_EVENT",
    "AI_ERROR_EVENT",
    "AI_EVENTS",
    "AI_PROFILE_DONE_EVENT",
    "AI_PROFILE_START_EVENT",
    "AI_SCREENSHOT_DONE_EVENT",
    "AI_SCREENSHOT_START_EVENT",
    "AI_SPEND_EVENT",
    "ERROR_EVENT",
    "LOG_EVENT",
    "NETWORK_RESET",
    "NETWORK_RESET_COMPLETE_EVENT",
    "PACKAGE_READER",
    "SESSION_START_EVENT",
    "STATUS_EVENT",
    "STEP_METRIC_EVENT",
    "AI_REQUEST_ALWAYS",
    "AI_REQUEST_BLOCK",
    "AI_REQUEST_MESSAGES",
    "ai_credential_fields",
    "device_field",
    "network_reset_field",
    "BIOGRAPHY",
    "CAPTION",
    "COMMENT_SKIP_AI_REFUSAL",
    "COMMENT_SKIP_CAPTION_LANGUAGE",
    "COMMENT_SKIP_COMMENT_LANGUAGE",
    "COMMENT_SKIP_DECISION_FAILED",
    "COMMENT_SKIP_EXCLUDED_TERMS",
    "COMMENT_SKIP_MISSING_CONTEXT",
    "COMMENT_SKIP_MODELS_UNMEASURED",
    "COMMENT_SKIP_POST_ADULT",
    "COMMENT_SKIP_POST_CHANGED",
    "COMMENT_SKIP_POST_DECLINED",
    "COMMENT_SKIP_POST_LANGUAGE",
    "COMMENT_SKIP_STAGE",
    "COMMENT_SKIP_WRITER_DECLINED",
    "COMMENT_SKIP_WRITER_FAILED",
    "PROFILE_LEFT_ADULT_CONTENT",
    "PROFILE_LEFT_REASON",
    "EXCLUDED_TERM",
    "EXCLUDED_TERMS",
    "EXCLUDED_TERM_PLACE",
    "EXCLUDED_TERM_REASON",
    "FULL_NAME",
    "POST_CAPTION_UNREAD",
    "POST_EXCLUDED_TERM",
    "TERM_EXCLUSION_EVENT",
    "USERNAME",
    "excluded_terms_field",
]
