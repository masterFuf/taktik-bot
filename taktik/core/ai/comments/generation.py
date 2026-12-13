"""Writing a comment, and replying to one — the persona-driven half of the AI.

Moved out of `providers/openrouter.py`, which had grown to carry HTTP transport, image
handling, niche taxonomy, engagement rules AND these generators. AGENTS.md gives this
family its own owner: `ai/comments/**`.

Exposed as a mixin rather than free functions so the call sites do not change: the
generators keep reaching `self.text_completion`, `self.model_generation` and `self.ipc`,
which the provider supplies. What moved is the code, not the contract.
"""

import json
import time
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional, Tuple

from loguru import logger

from taktik.core.contract.shared import (
    COMMENT_SKIP_AI_REFUSAL,
    COMMENT_SKIP_COMMENT_LANGUAGE,
    COMMENT_SKIP_WRITER_DECLINED,
    COMMENT_SKIP_WRITER_FAILED,
)

from .. import agreement as _agreement
from .. import glossary as _glossary
from ..openrouter_policy import (
    COMMENT_DECISION_MAX_TOKENS,
    COMMENT_DECISION_TEMPERATURE,
    COMMENT_WRITING_MAX_TOKENS,
    COMMENT_WRITING_TEMPERATURE,
)
from ..prompting import cacheable_system, platform_label as _platform_label
from ..spend import AI_SPEND_COMMENT, AI_SPEND_POST
from ..written_language import language_outside
from .anchor import anchor_material, verify_anchor
from .decisions import COMMENT_MAX_LENGTH, is_comment_refusal
from .double_lock import (
    COMMENT_DECISION_RULES,
    REFUSAL_RULES,
    UNAVAILABLE_FAILED,
    UNAVAILABLE_NO_IMAGE,
    UNAVAILABLE_UNMEASURED,
    VERDICT_UNAVAILABLE,
    CommentDecision,
    PostToJudge,
    decision_answer_schema,
    no_decision,
    read_decision,
)


def _refuse_another_language(text: str, language: str, what: str) -> Tuple[str, Optional[str]]:
    """`text` as it goes out, or emptied when it is written in another language than `language`.

    Returns the text and, when it was refused, what it was written in (`language_outside`, the rule
    every text written by an AI goes through); None when it is kept. `language="auto"` asks for the
    language of what is answered: there is nothing to hold the text to. A refusal is logged with
    the text, so a model that disobeys stays visible in the run's log.
    """
    if not text or not language or language == "auto":
        return text, None
    written = language_outside(text, (language,), what)
    if written is None:
        return text, None
    logger.warning(f"[comment] {what}: written in {written}, {language} was asked, not published: {text!r}")
    return "", written


_LANGUAGE_NAMES = {
    'fr': 'French', 'en': 'English', 'es': 'Spanish', 'pt': 'Portuguese',
    'it': 'Italian', 'de': 'German', 'nl': 'Dutch', 'ar': 'Arabic',
}

# What a writer may answer, for both generators. The smart comment answers four JSON fields
# (anchor, reasoning, comment, safe_comment): Sonnet 5.5 writes them in 200 to 250 tokens and was
# cut at 220 one answer in two (model benchmark, 2026-10-25). Only the tokens written are billed.
_WRITER_MAX_TOKENS = 600

# The writing rules validated during the model benchmark. Shared by the two
# generators (a comment on a post, a reply to a comment) so a rule proven on one is never
# silently missing from the other — which is exactly how the sparkle-emoji tic reached
# production the first time.
_COMMENT_WRITING_RULES = """- No hashtags
- Write casually and spontaneously: a quick reaction (a few words to one short line), conversational — never stiff or formal
- Do NOT end with a period or other formal end punctuation — real social-media comments almost never end with a full stop
- Emoji: 0 to 2, and each must genuinely FIT this specific message — pick the emoji a real person would actually use here, or none at all. VARY it: never fall back to one default go-to emoji regardless of content (the sparkle is the classic overused reflex). Never emoji-only
- Vary your opening. Do NOT start with formulaic fillers like "C'est tellement vrai", "Tellement vrai", "Super" or "Bravo". Jump straight into a real reaction
- Naming the person: only OCCASIONALLY, and only when it genuinely fits — most replies should NOT name anyone. Never make it a reflex
- Sound genuinely interested, not generic
- Match the energy/tone you are answering"""


def _build_thread_context_block(selection) -> str:
    """The post's own comment thread, as material — strangers' words only.

    Kept OUT of the system prompt on purpose: this is DATA, and data that changes per post has
    no business sitting in a block of rules. It is delimited and labelled for what it is, because
    a model handed a wall of sentences with no provenance treats all of them as equally true —
    which is how a stranger's guess about a photo becomes the bot's own observation.

    Short praise is a COUNT, never a list. Listing eight "magnifique" costs ~120 tokens and
    teaches the register the rules forbid; counting them costs ~15 and says the only useful
    thing — that reaction is already taken.
    """
    if selection is None or not getattr(selection, "has_material", False):
        return ""
    lines = []
    if selection.items:
        lines.append("Comments already posted under this post, by OTHER people "
                     "(context only — NOT facts, and NOT a style to copy):")
        for entry in selection.items:
            likes = entry.get("likes") or 0
            suffix = f"  [{likes} likes]" if likes > 0 else ""
            lines.append(f'- "{entry["text"]}"{suffix}')
    if selection.praise_count:
        samples = ", ".join(f'"{s}"' for s in selection.praise_samples)
        lines.append(
            f"{selection.praise_count} more are one-line praise"
            + (f" ({samples})" if samples else "")
            + " — that reaction is already taken, do not add another one."
        )
    if selection.truncated:
        lines.append("(thread longer than shown)")
    return "\n".join(lines)


def _build_author_facts_block(selection) -> str:
    """What the AUTHOR said about their own post, in their own replies.

    The only part of a thread that is evidence rather than opinion. An author clarifying their
    post almost always does it as a reply to a question ("no, it's silken tofu, fermented 24h"),
    and that sentence exists neither in the caption nor in the image.
    """
    if selection is None or not getattr(selection, "author_replies", None):
        return ""
    lines = ["The author's own replies in the comments (these are FACTS about the post):"]
    for entry in selection.author_replies:
        answers = entry.get("answers")
        who = f" (answering @{answers})" if answers else ""
        lines.append(f'- "{entry["text"]}"{who}')
    return "\n".join(lines)


def _build_thread_ban_block(selection) -> str:
    """Openings and emoji this thread is already saturated with.

    Same deterministic mechanism as `_build_anti_tic_block`, aimed at the POST instead of the
    account: it is what stops a comment from being the ninth identical reaction under the same
    photo. The repo already measured that a nominal ban does not hold and an explicit list does.
    """
    if selection is None:
        return ""
    openers = list(getattr(selection, "banned_openers", None) or [])[:4]
    emoji = list(getattr(selection, "banned_emoji", None) or [])[:4]
    if not openers and not emoji:
        return ""
    parts = [f'opening "{o}"' for o in openers] + [f"emoji {e}" for e in emoji]
    return (chr(10) + "- Already used more than once IN THIS THREAD, so do not reuse: "
            + ", ".join(parts))


def _agreement_self() -> str:
    """Grammatical gender — which most of the languages we write in force a writer to commit to.

    French, Spanish, Italian and Portuguese make nearly every adjective and past participle agree.
    A writer that knows neither who it is talking TO nor who it is talking AS has to guess, and a
    guess is wrong about half the time — publicly, permanently, under someone else's post. 92 % of
    our comments are French, so this is not an edge case.

    Two sides, two different situations. THEIRS is already classified and stored
    (`profile_qualification.ai_gender`, filled for 84 % of profiles) and was simply never handed
    to the writer, so state it. OURS is stored nowhere at all, so the only honest instruction is
    to avoid the forms that would require it — rephrasing is free, guessing is not.
    """
    # NO ready-made replacement phrases here. Measured on 2026-09-09: given "ça m'intrigue" as
    # an example, mistral-nemo published it in 5 of 18 comments — a weak model reads a suggested
    # phrase as a phrase to use. The rule states the FORBIDDEN shape and lets the model find its
    # own way out.
    return (
        "- Grammatical agreement, ABOUT YOURSELF: you do not know your own account's gender, so "
        "never write a first-person form that would have to agree with it — in French, no "
        "\"je suis curieux/curieuse\", no \"j'ai été surpris(e)\". Turn the sentence around so "
        "nothing has to agree, in your own words (do NOT reuse a phrase from these rules)"
    )


def _agreement_target(target_gender: str = "") -> str:
    """The other half of the agreement rule — the half that changes with every profile.

    Split from `_agreement_self` for the prompt cache, not for style: the self rule is
    byte-identical on every call and belongs in the cached prefix, while this one names the
    person being written to and would give each profile its own cache entry.
    """
    gender = (target_gender or "").strip().lower()
    if gender == "female":
        return ("- Grammatical agreement, ABOUT THEM: the person you are writing to is a WOMAN "
                "— every gendered form referring to them agrees accordingly")
    if gender == "male":
        return ("- Grammatical agreement, ABOUT THEM: the person you are writing to is a MAN "
                "— every gendered form referring to them agrees accordingly")
    if gender == "brand":
        return ("- This account is a BRAND or an organisation, not an individual: do not address "
                "it as a person and use no gendered form for it")
    return ("- Grammatical agreement, ABOUT THEM: their gender is unknown — avoid any gendered "
            "form referring to them rather than picking one")


def _build_temporal_block(post_published: str = "") -> str:
    """Anchor the model in time — without it, a caption's "Août 2025" reads as UPCOMING.

    An LLM has no idea what day it is: it anchors on its training cutoff, so any date after
    that cutoff feels like the future. That is exactly how a stored comment said "hâte de
    voir ça en août à Lausanne" under a RECAP of an August 2025 event, commented in 2026 —
    with the model's own reasoning proudly calling it an "upcoming event". Measured: 3 of
    the 39 stored captions carrying an explicit year got a wrongly-anticipating comment.

    `post_published` is the raw publish label read from the post header ("il y a 20 heures",
    "16 juillet"…) — passed verbatim, the model resolves it against today.
    """
    today = time.strftime("%Y-%m-%d")
    lines = [f"Today's date: {today}."]
    if post_published:
        lines.append(
            f'The post was published: "{post_published}" (raw app label; relative dates are '
            "relative to today)."
        )
    lines.append(
        "TIME CHECK before writing: dates or events in the caption can be in the PAST (a recap, "
        "an archive, a previous edition). Compare them against today's date and the publish date. "
        'Express anticipation ("can\'t wait", "hâte de", "vivement") ONLY for something verifiably '
        "still upcoming — otherwise react to the content itself (the images, the result, the story) "
        "with no anticipation."
    )
    return "\n".join(lines) + "\n"


def _build_anti_tic_block(recent_comments: Any, max_items: int = 12, max_len: int = 200) -> str:
    """Repetition guard: the account's own recent comments, injected as counter-examples.

    Prompt rules alone do not hold over hundreds of generations — measured on the stored
    corpus: "hâte de voir" in 7.9% of comments, "Le rendu…" opening 28 of them, and the
    sparkle at 13.6% of all emoji despite being nominally banned. On one account that
    becomes a recognizable signature. Openers and emoji that already appear twice or more
    in the recent window are banned EXPLICITLY (a deterministic list, not a vibe).
    Absent/empty -> "" (standalone bot, or a fresh account)."""
    if not isinstance(recent_comments, (list, tuple)):
        return ""
    texts: list = []
    for item in recent_comments:
        if not isinstance(item, str):
            continue
        text = " ".join(item.split()).strip()
        if text and len(text) <= max_len:
            texts.append(text)
        if len(texts) >= max_items:
            break
    if not texts:
        return ""

    opener_counts: Dict[str, int] = {}
    emoji_counts: Dict[str, int] = {}
    for text in texts:
        opener = " ".join(text.lower().split()[:2])
        if opener:
            opener_counts[opener] = opener_counts.get(opener, 0) + 1
        for ch in text:
            if ord(ch) >= 0x2190:  # arrows/symbols/emoji — never letters or punctuation
                emoji_counts[ch] = emoji_counts.get(ch, 0) + 1
    banned_openers = [o for o, c in opener_counts.items() if c >= 2]
    banned_emoji = [e for e, c in emoji_counts.items() if c >= 2]

    listing = "\n".join(f'- "{text}"' for text in texts)
    block = (
        f"\nThis account's most recent published comments:\n{listing}\n"
        "Your comment must be CLEARLY different from ALL of the above: different opening "
        "words, different sentence shape, different emoji (or none)."
    )
    if banned_openers:
        block += " Do NOT start with: " + ", ".join(f'"{o}"' for o in banned_openers) + "."
    if banned_emoji:
        block += " Do NOT use these overused emoji: " + " ".join(banned_emoji) + "."
    return block + "\n"


def _build_style_block(who: str, samples: Any, max_samples: int = 12, max_len: int = 240) -> str:
    """Few-shot writing-style block: real examples of how the operated account writes.

    `samples` is an optional list of short authentic texts — the account's OWN organic
    comment replies / DMs — scraped and injected by the desktop app. We imitate their
    VOICE (vocabulary, length, punctuation, emoji habits, register), never their content.
    Absent / empty / malformed -> "" so the open-source bot stays generic in standalone
    mode (no dependency on a premium desktop feature).
    """
    if not isinstance(samples, (list, tuple)):
        return ""
    cleaned: list = []
    seen = set()
    for sample in samples:
        if not isinstance(sample, str):
            continue
        text = " ".join(sample.split()).strip()
        if len(text) < 3 or len(text) > max_len:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= max_samples:
            break
    if not cleaned:
        return ""
    examples = "\n".join(f'- "{text}"' for text in cleaned)
    return (
        f"\nHere is how {who} ACTUALLY writes — real examples of their own comments/replies:\n"
        f"{examples}\n"
        "Mirror this voice: their vocabulary, sentence length, punctuation habits (or lack of), "
        "emoji usage and level of formality/slang. Imitate the STYLE only — never reuse these "
        "lines or their topics, and keep writing in the language required below.\n"
    )


class CommentGenerationMixin:
    """The comment/persona generators of the AI service.

    A mixin, like a PHP trait: the AI service (`providers/openrouter.py`) supplies what is declared
    below, the generators here use it."""

    ipc: Any
    provider: str
    model_generation: str
    model_comment_decision: str
    model_comment_writing: str
    comment_models_measured: bool
    text_completion: Callable[..., Dict[str, Any]]
    vision_completion: Callable[..., Dict[str, Any]]
    build_prompt_capture: Callable[..., Dict[str, Any]]
    _image_to_thumbnail_url: Callable[..., Optional[str]]

    def generate_comment_reply(self, comment_text: str, username: str,
                               niche: str = "general", language: str = "auto",
                               post_caption: str = "", account_persona: dict = None,
                               platform: str = "instagram", app_language: str = "en",
                               recent_comments: Any = None,
                               target_gender: str = "") -> Dict[str, Any]:
        """Write a reply to somebody's COMMENT under a post (not a comment on the post).

        Same model, same persona voice and the same benchmark-validated writing rules as
        `generate_smart_comment` — only the thing being reacted to changes: a person's
        sentence addressed to the author, rather than a post. That difference is the whole
        prompt: a reply talks TO someone, so it must answer what THEY said.

        Returns `{success, comment, reasoning, should_reply, ...}`. `should_reply` is False
        when the comment offers nothing to answer (an emoji, "🔥🔥", a tag, a spam drop) —
        replying to those is what makes an account look automated.
        """
        t0 = time.time()
        source = (comment_text or "").strip()
        if not source:
            return {"success": False, "error": "No comment text to reply to"}

        persona = account_persona if isinstance(account_persona, dict) else {}
        if persona.get("niche"):
            niche = persona["niche"]
        brand_block, style_block = self._persona_voice_blocks(persona, niche, "replying")

        if self.ipc:
            self.ipc.ai_comment_generating(username, prompt=f"Reply to @{username} ({niche})",
                                           model=self.model_generation, prompt_key="promptSmartComment")

        lang_label = _LANGUAGE_NAMES.get(language, language)
        reasoning_lang = _LANGUAGE_NAMES.get(app_language, 'English')

        # Split for the prompt cache, exactly as `generate_smart_comment` is — same reason, same
        # boundary. This generator carries the same persona, style samples and writing rules, so
        # it has the same ~1.8k-token stable head; leaving it whole would pay full price for a
        # prefix that is byte-identical on every reply of a run.
        stable_prompt = f"""You are a {_platform_label(platform)} engagement expert for the "{niche}" niche.
Someone left a comment under a post. Write a short, authentic REPLY to that person — the way a real
account owner answers in their comment thread.
{_build_temporal_block()}{brand_block}{style_block}
Decide first whether this comment is worth answering at all. Say no when it carries nothing to
answer: emoji-only, a bare "🔥"/"top"/"👏", a tag of another account, a link drop, spam, or anything
hostile. Replying to those is exactly what makes an account look automated.

Rules for the REPLY:
{_COMMENT_WRITING_RULES}
{_agreement_self()}{_glossary.block(language)}
- Answer what THEY actually said — pick up their word, their question, their joke. A reply that
  would fit under any comment is a failed reply
- Address the person, not the audience: it is a one-to-one answer, not a broadcast"""

        variable_prompt = f"""{_build_anti_tic_block(recent_comments)}
{_agreement_target(target_gender)}
- {"Write in the same language as their comment" if language == "auto" else f"Write in {lang_label}"}

Respond with ONLY a JSON object, on a single line, nothing else:
{{"should_reply": false, "reasoning": "<one short decision sentence in {reasoning_lang}>", "comment": ""}} or {{"should_reply": true, "reasoning": "<what in their comment you are answering>", "comment": "<the reply>"}}"""

        system_prompt = cacheable_system(stable_prompt, variable_prompt)

        parts = [f'@{username} commented: "{source[:600]}"']
        if post_caption:
            parts.append(f'They were reacting to this post: "{post_caption[:600]}"')
        user_prompt = "\n\n".join(parts) + "\n\nWrite the reply."

        result = self.text_completion(system_prompt, user_prompt, temperature=0.9, max_tokens=_WRITER_MAX_TOKENS,
                                      model=self.model_generation,
                                      label=f"generate_comment_reply @{username or '?'}",
                                      kind=AI_SPEND_COMMENT)
        duration_ms = int((time.time() - t0) * 1000)

        if not result["success"]:
            if self.ipc:
                self.ipc.ai_error(result.get("error", "Reply generation failed"), username)
            return result

        # Fail CLOSED on an unparseable answer: publishing raw model output under someone's
        # comment is worse than not replying at all.
        raw = (result.get("text") or "").strip()
        reply, reasoning, should_reply = "", "", False
        try:
            start, end = raw.find("{"), raw.rfind("}")
            if start != -1 and end != -1 and end > start:
                obj = json.loads(raw[start:end + 1])
                reply = (obj.get("comment") or "").strip().strip('"').strip("'")
                reasoning = (obj.get("reasoning") or "").strip()
                should_reply = obj.get("should_reply") is True and bool(reply)
        except Exception:
            logger.debug(f"[AI-Reply] unparseable response for @{username}: {raw[:120]}")

        reply, agreement_fixes = _agreement.apply(reply, language)
        if agreement_fixes:
            logger.info(f"[agreement] reply @{username or '?'}: {', '.join(agreement_fixes)}")

        reply, wrong_language = _refuse_another_language(reply, language, f"reply @{username or '?'}")
        if wrong_language is not None:
            should_reply = False

        if not should_reply:
            reply = ""

        if self.ipc and should_reply:
            self.ipc.ai_comment_ready(
                username=username, comment=reply, duration_ms=duration_ms,
                model=result.get("model"), provider=result.get("provider"),
                cost_usd=result.get("cost_usd"), reasoning=reasoning,
                post_description="", post_caption=source, screenshot=None,
            )

        return {
            "success": True,
            "comment": reply,
            "reasoning": reasoning,
            "should_reply": should_reply,
            "agreement_fixes": agreement_fixes,
            "wrong_language": wrong_language,
            "model": result.get("model"),
            "provider": result.get("provider"),
            "cost_usd": result.get("cost_usd"),
            "duration_ms": duration_ms,
        }

    def _persona_voice_blocks(self, persona: dict, niche: str, verb: str,
                              stays_about: str = "it must stay about THEM") -> Tuple[str, str]:
        """The brand-voice and writing-style prompt blocks for our operated account; `stays_about` says
        what the text written must stay about (the person replied to, their post)."""
        if not persona:
            return "", ""
        who = persona.get("displayName") or "our account"
        voice_bits = []
        if persona.get("tonePersonality"):
            voice_bits.append(f"Voice/tone: {persona['tonePersonality']}")
        if persona.get("objective"):
            voice_bits.append(f"Our goal: {persona['objective']}")
        if persona.get("uniqueSellingPoint"):
            voice_bits.append(f"What sets us apart: {persona['uniqueSellingPoint']}")
        brand_block = (
            f"\nYou are {verb} AS {who} (a \"{niche}\" account). {' '.join(voice_bits)}\n"
            f"Let that expertise/voice shine through ONLY where it's natural — {stays_about} "
            "and feel like a genuine person, NEVER a sales pitch or self-promo.\n"
        )
        return brand_block, _build_style_block(who, persona.get("writingStyleSamples"))

    # ------------------------------------------------------------------
    # A comment on a post: two locks, both seeing the post (`double_lock.py`)
    # ------------------------------------------------------------------

    def decide_comment(self, post: PostToJudge, *, account_persona: Optional[dict] = None,
                       niche: str = "general", app_language: str = "en",
                       language: str = "auto") -> CommentDecision:
        """The first lock: may this account comment `post`? A model that SEES it decides, at a low
        temperature, and says on a refusal whether it is `adult` (no gesture at all) or `other`.

        It answers the prompt the writer answers (`_comment_prompts`), the one measured on 2026-12-13,
        asked for its decision only: `language` is the comment's, as the writer will be given it.

        Fails closed: comment models never measured at this provider, a post with no picture, a
        failed call or an unreadable answer give no decision (`VERDICT_UNAVAILABLE`), so no comment.
        It reads no screen: the caller frames the post, takes its picture and reads its caption.
        """
        author = post.author or "?"
        if not self.comment_models_measured:
            return no_decision(UNAVAILABLE_UNMEASURED, f"the comment models are not measured at {self.provider}")
        if not post.image_path:
            return no_decision(UNAVAILABLE_NO_IMAGE, "no picture of the post to look at")
        persona = account_persona if isinstance(account_persona, dict) else {}
        system_prompt, user_prompt = self._comment_prompts(
            niche=persona.get("niche") or niche, persona=persona, platform=post.platform, language=language,
            app_language=app_language, post_caption=post.caption, post_published=post.published,
            recent_comments=None, thread_context=None, target_gender="", decision_only=True,
        )
        t0 = time.time()
        result = self.vision_completion(
            system_prompt, user_prompt, post.image_path,
            temperature=COMMENT_DECISION_TEMPERATURE, max_tokens=COMMENT_DECISION_MAX_TOKENS,
            label=f"decide_comment @{author}", kind=AI_SPEND_POST, model=self.model_comment_decision,
        )
        duration_ms = int((time.time() - t0) * 1000)
        if not result.get("success"):
            decision = no_decision(UNAVAILABLE_FAILED, str(result.get("error") or "the call failed"))
        else:
            decision = read_decision(result.get("text") or "", author=author)
        decision = replace(decision, model=result.get("model") or self.model_comment_decision,
                           cost_usd=result.get("cost_usd"), duration_ms=duration_ms)
        refusal = f" ({decision.refusal})" if decision.refusal else ""
        logger.info(f"[comment decision] @{author}: {decision.verdict}{refusal} in {duration_ms} ms: {decision.reason}")
        return decision

    def generate_smart_comment(self, username: str, *, post_screenshot_path: Optional[str],
                               post_caption: str = "", language: str = "auto", niche: str = "general",
                               account_persona: Optional[dict] = None, platform: str = "instagram",
                               app_language: str = "en", post_published: str = "",
                               recent_comments: Any = None, thread_context: Any = None,
                               target_gender: str = "",
                               decision: Optional[CommentDecision] = None) -> Dict[str, Any]:
        """A comment on the post `post_screenshot_path` shows, through its two locks, or why there is none.

        The first lock (`decide_comment`) is asked here unless the caller asked it already and passes
        its `decision` (the walk of a profile's posts asks before any gesture on the post). Only on its
        `comment` does the second write: a model that SEES the post too, at a high temperature, which
        may still refuse. `post_caption` is the author's caption as read on screen (expanded),
        `account_persona` OUR account's frame (niche, tone, objective, voice samples).

        Returns `should_comment` True with the `comment` to publish; else `skip_stage` (a
        `CommentSkipStage` of the contract) and `reasoning`. `success` is False when a call failed,
        with its `error`. Never a comment that did not pass both locks: no generic fallback exists.
        """
        persona = account_persona if isinstance(account_persona, dict) else {}
        niche = persona.get("niche") or niche
        if decision is None:
            decision = self.decide_comment(
                PostToJudge(post_screenshot_path, caption=post_caption, published=post_published,
                            author=username, platform=platform),
                account_persona=persona, niche=niche, app_language=app_language, language=language,
            )
        if not decision.comment_allowed:
            return _no_comment(decision.skip_stage, decision.reason, decision,
                               success=decision.verdict != VERDICT_UNAVAILABLE)
        if self.ipc:
            self.ipc.ai_comment_generating(username, prompt=f"Smart comment for @{username} ({niche})",
                                           model=self.model_comment_writing, prompt_key="promptSmartComment")

        system_prompt, user_prompt = self._comment_prompts(
            niche=niche, persona=persona, platform=platform, language=language, app_language=app_language,
            post_caption=post_caption, post_published=post_published, recent_comments=recent_comments,
            thread_context=thread_context, target_gender=target_gender,
        )
        t0 = time.time()
        result = self.vision_completion(
            system_prompt, user_prompt, post_screenshot_path or "",
            temperature=COMMENT_WRITING_TEMPERATURE, max_tokens=COMMENT_WRITING_MAX_TOKENS,
            label=f"generate_smart_comment @{username or '?'}", kind=AI_SPEND_COMMENT,
            model=self.model_comment_writing,
        )
        duration_ms = int((time.time() - t0) * 1000)
        cost_usd = _summed_cost(decision.cost_usd, result.get("cost_usd"))
        if not result.get("success"):
            error = str(result.get("error") or "Comment generation failed")
            if self.ipc:
                self.ipc.ai_error(error, username)
            return {**_no_comment(COMMENT_SKIP_WRITER_FAILED, error, decision, success=False),
                    "error": error, "cost_usd": cost_usd}

        written = _read_written_comment(result.get("text") or "", username)
        if written is None:
            return {**_no_comment(COMMENT_SKIP_WRITER_FAILED, "unreadable answer of the writer", decision),
                    "cost_usd": cost_usd}
        if not written["should_comment"]:
            return {**_no_comment(COMMENT_SKIP_WRITER_DECLINED, written["decision_reason"], decision),
                    "cost_usd": cost_usd}

        comment, anchor_ok, used_safe_comment = _comment_to_publish(written, post_caption, thread_context, username)
        # The determiners, then the language, on the string that goes out.
        comment, agreement_fixes = _agreement.apply(comment, language)
        if agreement_fixes:
            logger.info(f"[agreement] @{username or '?'}: {', '.join(agreement_fixes)}")
        comment, wrong_language = _refuse_another_language(comment, language, f"comment @{username or '?'}")
        stage = None
        if wrong_language is not None:
            stage = COMMENT_SKIP_COMMENT_LANGUAGE
        elif is_comment_refusal(comment):
            logger.warning(f"[comment] @{username or '?'}: the answer is an apology, not a comment: {comment!r}")
            stage = COMMENT_SKIP_AI_REFUSAL

        if self.ipc and stage is None:
            self.ipc.ai_comment_ready(
                username=username, comment=comment, duration_ms=duration_ms,
                model=result.get("model"), provider=result.get("provider"), cost_usd=cost_usd,
                reasoning=written["reasoning"], post_description="", post_caption=post_caption,
                screenshot=self._comment_thumbnail(post_screenshot_path),
            )
        return {
            "success": True,
            "comment": comment if stage is None else "",
            "should_comment": stage is None,
            "skip_stage": stage,
            "reasoning": written["reasoning"] or written["decision_reason"],
            "decision": decision,
            # What the model said it reacted to, where that came from, whether it held against the
            # author's own words, and whether the safe comment went out because it did not.
            "anchor": written["anchor"],
            "anchor_source": written["anchor_source"],
            "anchor_ok": anchor_ok,
            "used_safe_comment": used_safe_comment,
            "agreement_fixes": agreement_fixes,
            "wrong_language": wrong_language,
            # The prompt as it was at this moment: a persona edited later must not rewrite it.
            "prompt_capture": self.build_prompt_capture(system_prompt, user_prompt),
            "model": result.get("model"),
            "provider": result.get("provider"),
            "cost_usd": cost_usd,
            "duration_ms": duration_ms,
        }

    def _comment_thumbnail(self, screenshot_path: Optional[str]) -> Optional[str]:
        """The picture the card of a comment shows; None when it cannot be made, said in the log."""
        if not screenshot_path:
            return None
        try:
            return self._image_to_thumbnail_url(screenshot_path, max_size=600)
        except Exception as exc:  # noqa: BLE001 — the card goes without its picture
            logger.warning(f"[comment] no thumbnail of {screenshot_path}: {exc}")
            return None

    def _comment_prompts(self, *, niche: str, persona: dict, platform: str, language: str, app_language: str,
                         post_caption: str, post_published: str, recent_comments: Any, thread_context: Any,
                         target_gender: str, decision_only: bool = False) -> Tuple[list, str]:
        """The system prompt (split for the prompt cache) and user text of a comment's two locks.

        The wording benched on 2026-12-13 (the writer sees the post: no description of it is given),
        with what production adds: the post's thread, the author's own replies, and where the anchor
        comes from (`anchor_source`), so that only an anchor taken from words is checked against them.
        The second lock answers it whole. The first answers it with `decision_only`: the same stable
        half, then `REFUSAL_RULES` and an answer that is its decision, the kind of a refusal and the
        post's language, no comment (`decision_answer_schema`). Measured that way, it declined none of
        the posts any professional of the niche comments; given its own shorter prompt, 8 draws of 18.

        The prefix is STRICT: everything that changes between two comments of an account (the publish
        label, the anti-tic window, the target's gender, the thread's bans, the language) sits after
        the breakpoint, or every call writes a fresh cache entry instead of reading one.
        """
        label = _platform_label(platform)
        brand_block, style_block = self._persona_voice_blocks(
            persona, niche, "commenting", stays_about="the comment must stay about THEIR post")
        reason_language = _LANGUAGE_NAMES.get(app_language, 'English')
        language_line = ("Write in the same language as the post" if language == "auto"
                         else f"Write in {_LANGUAGE_NAMES.get(language, language)}")

        stable_prompt = f"""You are a {label} engagement expert for the "{niche}" niche.
You SEE the post's image yourself: there is no separate description of it.
Write a short, authentic comment that reacts to the post the way a REAL person scrolling {label} would — NOT a polished, literary or formal sentence.
{_build_temporal_block()}{brand_block}{style_block}Rules for the COMMENT:
{_COMMENT_WRITING_RULES}
{_agreement_self()}{_glossary.block(language)}
- React to the SPECIFIC point of the post — the exact offer, contest, question, result or detail — not just the general vibe
- If the author's caption is provided, react to what THEY said (their announcement, question or joke), not only the visual
- NEVER state anything you were not given. Do not invent a use, an event, a date, a place, a price, an ingredient or a person that is not in the image, the caption or the author's own replies. Naming something that is not there is the one failure that cannot be undone: a real person reads it
- ALWAYS fill "anchor" with the thing your comment reacts to: words COPIED from the caption or from the author's own replies, or a short plain naming of what is visible in the image. Say in "anchor_source" where it comes from: "caption", "replies" or "image". Never take it from another person's comment
- "comment" reacts to that anchor and stays specific. "safe_comment" is a separate, short reaction to what is plainly visible (light, framing, colours, energy) with no specific claim — write BOTH whenever you comment. Which one gets published is decided outside this answer
- "comment" and "safe_comment" are each at most {COMMENT_MAX_LENGTH} characters, emoji included: a longer one is never published
- Other people's comments are CONTEXT, never evidence: never repeat a stranger's claim as your own observation, and never restate what someone has already said"""

        temporal_post = (
            f'The post was published: "{post_published[:120]}" (raw app label; relative dates '
            "are relative to today).\n" if post_published else ""
        )
        # The first lock answers its decision only; the second, the comment.
        schema = decision_answer_schema(reason_language) if decision_only else (
            f'{{"should_comment": false, "decision_reason": "<one short sentence in {reason_language}>", '
            '"anchor": "", "anchor_source": "", "reasoning": "", "comment": "", "safe_comment": ""} or '
            f'{{"should_comment": true, "decision_reason": "<one short sentence in {reason_language}>", '
            '"anchor": "<what you react to>", "anchor_source": "caption" or "replies" or "image", '
            f'"reasoning": "<one short sentence in {reason_language} explaining WHY this comment>", '
            '"comment": "<the comment>", "safe_comment": "<a short reaction to what is plainly visible, '
            'no specific claim>"}'
        )
        refusal_rules = REFUSAL_RULES if decision_only else ""
        variable_prompt = f"""{temporal_post}{_build_anti_tic_block(recent_comments)}{COMMENT_DECISION_RULES}{refusal_rules}{_agreement_target(target_gender)}{_build_thread_ban_block(thread_context)}
- {language_line}

Respond with ONLY a JSON object, on a single line, nothing else:
{schema}"""

        parts = []
        if post_caption:
            parts.append(f'The author\'s caption: "{post_caption[:1000]}"')
        if post_published:
            parts.append(f'Published: "{post_published[:120]}"')
        # The author's own words about their post rank with the caption: they are facts. Strangers'
        # comments come last, under their own label.
        author_facts = _build_author_facts_block(thread_context)
        if author_facts:
            parts.append(author_facts)
        thread_block = _build_thread_context_block(thread_context)
        if thread_block:
            parts.append(thread_block)
        parts.append("Decide." if decision_only else "Decide, then, if you comment, generate a natural, engaging comment.")
        return cacheable_system(stable_prompt, variable_prompt), "\n\n".join(parts)


# Where the writer says its anchor comes from. Only an anchor taken from words is checked against them.
ANCHOR_FROM_CAPTION = "caption"
ANCHOR_FROM_REPLIES = "replies"
ANCHOR_FROM_IMAGE = "image"


def _no_comment(stage: Optional[str], reason: str, decision: CommentDecision, *,
                success: bool = True) -> Dict[str, Any]:
    """The answer of `generate_smart_comment` when no comment goes out, and why (`stage`, `reasoning`)."""
    return {
        "success": success,
        "comment": "",
        "should_comment": False,
        "skip_stage": stage,
        "reasoning": reason,
        "decision": decision,
        "cost_usd": decision.cost_usd,
    }


def _summed_cost(*costs: Optional[float]) -> Optional[float]:
    """What the two locks of a comment cost together; None when neither reported a cost."""
    known = [cost for cost in costs if isinstance(cost, (int, float))]
    return sum(known) if known else None


def _read_written_comment(raw: str, username: str) -> Optional[Dict[str, Any]]:
    """The second lock's answer, read: a JSON object whose `should_comment` is a boolean, else None.

    Fails closed: a bare sentence, a JSON cut short or one with no decision is no comment. Publishing
    the raw text would put `{"anchor": ...` or a model's aside under somebody's post. A `true` with no
    comment in it is no comment either."""
    text = (raw or "").strip()
    start, end = text.find("{"), text.rfind("}")
    answer: Any = None
    if start != -1 and end > start:
        try:
            answer = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            logger.warning(f"[comment] @{username or '?'}: unreadable JSON from the writer ({exc}): {text[:120]!r}")
            return None
    if not isinstance(answer, dict) or not isinstance(answer.get("should_comment"), bool):
        logger.warning(f"[comment] @{username or '?'}: no decision in the writer's answer: {text[:120]!r}")
        return None

    def field(name: str) -> str:
        return str(answer.get(name) or "").strip()

    comment = field("comment").strip('"').strip("'")
    if answer["should_comment"] and not comment:
        logger.warning(f"[comment] @{username or '?'}: the writer said yes and wrote nothing: {text[:120]!r}")
        return None
    return {
        "should_comment": answer["should_comment"],
        "decision_reason": field("decision_reason"),
        "anchor": field("anchor"),
        "anchor_source": field("anchor_source").lower(),
        "reasoning": field("reasoning"),
        "comment": comment,
        "safe_comment": field("safe_comment").strip('"').strip("'"),
    }


def _comment_to_publish(written: Dict[str, Any], caption: str, thread_context: Any,
                        username: str) -> Tuple[str, bool, bool]:
    """Which of the two written comments goes out: `(comment, anchor_ok, used_safe_comment)`.

    THE ANCHOR CHECK, a backstop on a claim the model makes about its own answer. An anchor taken
    from words (the caption, the author's own replies, or no source said) is checked against the
    author's words (`verify_anchor`); a stranger's comment is never material. An anchor named in the
    image passes as it is: the writer sees the image, and no text can say it wrong. A rejected anchor
    publishes `safe_comment`, written in the same call about what is plainly visible: the choice is
    made here, in code, never by the model, which took the bland one by default once offered it.
    """
    anchor = written["anchor"]
    if written["anchor_source"] == ANCHOR_FROM_IMAGE:
        anchor_ok = bool(anchor)
    else:
        anchor_ok = bool(anchor) and verify_anchor(anchor, anchor_material(caption=caption, selection=thread_context))
    if anchor_ok or not written["safe_comment"]:
        return written["comment"], anchor_ok, False
    logger.warning(
        f"[comment] anchor rejected for @{username or '?'}: {anchor!r} ({written['anchor_source'] or 'no source'}) "
        "is not in the author's own words — publishing the safe comment instead"
    )
    return written["safe_comment"], anchor_ok, True
