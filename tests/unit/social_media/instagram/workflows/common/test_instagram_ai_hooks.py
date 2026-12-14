from taktik.core.social_media.instagram.ui.selectors.surfaces.post import (
    POST_DETAIL_SELECTORS,
)
import pytest

from taktik.core.shared.text import detect_text_language
from taktik.core.social_media.instagram.workflows.common.ai_hooks import (
    crop_screenshot_to_post,
    install_instagram_ai_hooks,
    _load_cached_qualification,
    _resolve_comment_language,
)


class FakeElement:
    def __init__(self, exists, bounds=None):
        self.exists = exists
        self.info = {"bounds": bounds or {}}


class FakeDevice:
    def __init__(self, elements):
        self.elements = elements

    def xpath(self, selector):
        return self.elements.get(selector, FakeElement(False))


class FakeImage:
    size = (100, 200)

    def __init__(self):
        self.crop_box = None

    def crop(self, box):
        cropped = FakeImage()
        cropped.crop_box = box
        return cropped


def test_crop_screenshot_to_post_uses_post_selector_catalogs():
    image = FakeImage()
    device = FakeDevice(
        {
            POST_DETAIL_SELECTORS.ai_crop_header_selectors[0]: FakeElement(
                True,
                {"top": 40},
            ),
            POST_DETAIL_SELECTORS.ai_crop_button_row_selectors[0]: FakeElement(
                True,
                {"bottom": 150},
            ),
        }
    )

    cropped = crop_screenshot_to_post(image, device)

    assert cropped.crop_box == (0, 32, 100, 156)


def test_install_ai_hooks_without_device_is_noop_and_logs_warning():
    logs = []

    install_instagram_ai_hooks(
        ai=object(),
        ai_config={"smartComments": True},
        device=None,
        log=lambda level, message: logs.append((level, message)),
    )

    assert logs == [("warning", "AI hooks: no device available, skipping")]


@pytest.mark.parametrize(
    "base_lang, post_language, expected",
    [
        # base_lang = account preferred language (fallback app). Allowed = {base_lang, English}.
        ("fr", "French", "fr"),           # post in base language -> comment in it
        ("fr", "english", "en"),          # English always allowed (case-insensitive)
        ("fr", "Spanish", None),          # other language -> skip
        ("fr", "Chinese", None),
        ("fr", None, "fr"),               # undetected -> default to base language
        ("fr", "", "fr"),
        ("en", "English", "en"),
        ("en", "French", None),           # EN account: French is NOT allowed (only English)
        ("en", None, "en"),
        ("en", "Mandarin", None),
        # Account targeting a non-FR/EN audience (preferred_language beyond fr/en).
        ("es", "Spanish", "es"),
        ("es", "español", "es"),
        ("es", "Castellano", "es"),
        ("es", "English", "en"),          # English still allowed for a Spanish account
        ("es", "French", None),           # Spanish account, French post -> skip
        ("es", None, "es"),
        ("de", "German", "de"),
        ("ar", "Arabic", "ar"),
        ("it", "Italian", "it"),
        ("pt", "Portuguese", "pt"),
        # Robustness: a name that merely CONTAINS "en" must not be read as English.
        ("fr", "Slovenian", None),
        # The model may emit a code instead of a name.
        ("fr", "fr", "fr"),
        ("fr", "en", "en"),
        # Decorated name (flag/extra) still resolves via startswith.
        ("fr", "French (Français)", "fr"),
    ],
)
def test_resolve_comment_language_policy(base_lang, post_language, expected):
    assert _resolve_comment_language(base_lang, post_language) == expected


@pytest.mark.parametrize(
    "base_lang, caption, expected",
    [
        # The account language is the ANCHOR; the CAPTION decides the comment language, never the
        # vision guess. This is the effective policy the smart-comment hook applies.
        # French account, French caption -> French (the account.two regression).
        ("fr", "Venez voir, revoir ou découvrir les IMPROMPTU pour deux concepts d'improvisa… more", "fr"),
        # French account, English caption -> English is allowed as the bilingual 2nd language.
        ("fr", "Omg this sounds so fun! love both concepts", "en"),
        # French account, caption too short/ambiguous -> DEFAULT to the account language (NOT English).
        ("fr", "🎉🎉", "fr"),
        ("fr", "", "fr"),
        ("fr", None, "fr"),
        # English account: English caption -> English; a French post -> skip (an English-only
        # account doesn't claim to speak French, so commenting in French isn't credible).
        ("en", "The new collection is finally here, check it out", "en"),
        ("en", "Venez nous voir pour deux concepts avec les amis", None),
        # A caption in another language the detector reads: the "third language -> skip"
        # branch fires on the caption itself, not only on a vision veto.
        ("fr", "Nuestra nueva colección ya está disponible, ven a verla este sábado", None),
        ("fr", "Unsere neue Kollektion ist endlich da, schaut am Samstag vorbei", None),
        ("fr", "La nuova collezione è finalmente arrivata, venite a trovarci con tutti gli amici", None),
        ("en", "A nova coleção já está disponível, venha conhecer na loja", None),
        # An account that speaks the caption's language answers in it.
        ("es", "Nuestra nueva colección ya está disponible, ven a verla este sábado", "es"),
        ("de", "Unsere neue Kollektion ist endlich da, schaut am Samstag vorbei", "de"),
        # An account whose language is unknown writes French or English, never a third language.
        (None, "Nuestra nueva colección ya está disponible, ven a verla este sábado", None),
        (None, "Unsere neue Kollektion ist endlich da, schaut am Samstag vorbei", None),
        (None, "Venez nous voir pour deux concepts avec les amis", "fr"),
        (None, "The new collection is finally here, check it out", "en"),
    ],
)
def test_effective_comment_language_from_caption(base_lang, caption, expected):
    # Mirrors the hook: comment language = _resolve_comment_language(account_lang, caption_language).
    assert _resolve_comment_language(base_lang, detect_text_language(caption)) == expected


class _FakeDb:
    def __init__(self, rows):
        self._rows = rows

    def get_profiles_by_usernames(self, usernames):
        return list(self._rows)


def _patch_db(monkeypatch, rows):
    monkeypatch.setattr(
        "taktik.core.database.local.service.get_local_database",
        lambda: _FakeDb(rows),
    )


@pytest.fixture(autouse=True)
def _empty_qualification_store(monkeypatch):
    """The comment hook reads the qualification cache: it starts empty, `_patch_db` fills it."""
    _patch_db(monkeypatch, [])


def test_load_cached_qualification_reuses_stored_niche(monkeypatch):
    # A profile already AI-qualified in the DB is returned so the interaction hook can reuse it
    # instead of re-paying for a fresh vision classification.
    _patch_db(monkeypatch, [{"username": "known", "niche": "fitness", "niche_category": "sport"}])
    row = _load_cached_qualification("known")
    assert row is not None
    assert row["niche"] == "fitness"


def test_load_cached_qualification_matches_case_insensitively(monkeypatch):
    _patch_db(monkeypatch, [{"username": "Known_User", "profession": "coach"}])
    assert _load_cached_qualification("known_user") is not None


def test_load_cached_qualification_none_when_not_ai_qualified(monkeypatch):
    # A bare profile row with no niche/category/profession must NOT be treated as qualified.
    _patch_db(monkeypatch, [{"username": "bare", "full_name": "Bare Profile"}])
    assert _load_cached_qualification("bare") is None


def test_load_cached_qualification_none_when_absent(monkeypatch):
    _patch_db(monkeypatch, [])
    assert _load_cached_qualification("ghost") is None


def test_load_cached_qualification_handles_db_errors(monkeypatch):
    def _boom():
        raise RuntimeError("db down")

    monkeypatch.setattr("taktik.core.database.local.service.get_local_database", _boom)
    assert _load_cached_qualification("whoever") is None


# ---------------------------------------------------------------------------
# Cached-profile relevance verdict (the gating cache hole)
# ---------------------------------------------------------------------------
# A profile already AI-qualified reuses its stored niche and skips the vision call — which also
# skipped the engagement verdict, so cached profiles were NEVER gated (fail-open). With gating on,
# the hook now judges the KNOWN niche against the account persona via a cheap text-only call.

def _install_profile_hook(
    monkeypatch,
    fake_ai,
    ai_config,
    captured,
    log=None,
    decision_provider=None,
    device=None,
):
    from taktik.core.social_media.instagram.actions.base.base_business.interaction_engine import (
        InteractionEngineMixin,
    )

    def fake_perform(self_engine, username, config, profile_data=None):
        captured["profile_data"] = profile_data
        return "performed"

    # Patch BEFORE install so the hook's original_perform captures the fake; pytest's monkeypatch
    # restores the REAL method afterwards even though install overwrote the attribute again.
    monkeypatch.setattr(InteractionEngineMixin, "_perform_interactions_on_profile", fake_perform)
    # Silence the Agent-card emission (module-level IPCEmitter writes JSON to stdout).
    monkeypatch.setattr(
        "taktik.core.social_media.instagram.workflows.common.ai_hooks.IPCEmitter.emit_action",
        staticmethod(lambda *a, **k: None),
    )
    install_instagram_ai_hooks(
        ai=fake_ai,
        ai_config=ai_config,
        device=device or object(),
        log=log or (lambda *a: None),
        decision_provider=decision_provider,
    )
    return InteractionEngineMixin


GATING = {"enabled": True, "minScore": 0.4, "maskIntents": True, "dryRun": False}
CACHED_ROW = {"username": "known", "niche": "Hair & Nail Art", "niche_category": "beauty_wellness"}


def test_cached_profile_gets_text_verdict_when_gating_on(monkeypatch):
    _patch_db(monkeypatch, [CACHED_ROW])
    captured = {}

    class FakeAI:
        def engagement_verdict_for_known_profile(self, **kwargs):
            captured["verdict_kwargs"] = kwargs
            return {"success": True, "engagement": {
                "relevant": True, "follow": True, "comment": False, "like": True,
                "score": 0.8, "reason": "adjacent",
            }}

    engine_cls = _install_profile_hook(
        monkeypatch, FakeAI(),
        {"profileAnalysis": True, "accountNiche": "beauty_wellness", "relevanceGating": GATING},
        captured,
    )
    profile_data = {}
    result = engine_cls._perform_interactions_on_profile(object(), "known", {}, profile_data)

    assert result == "performed"
    # The verdict AND the gating settings reached the engine (what apply_relevance_gating consumes).
    assert captured["profile_data"]["ai_engagement"]["relevant"] is True
    assert captured["profile_data"]["ai_relevance_gating"] == GATING
    # Judged relative to the operated account, fed from the CACHED classification.
    assert captured["verdict_kwargs"]["account_niche"] == "beauty_wellness"
    assert captured["verdict_kwargs"]["cached"]["niche"] == "Hair & Nail Art"
    # The reuse markers stay (no vision re-analysis happened).
    assert captured["profile_data"]["ai_reused_qualification"] is True


def test_relevance_log_labels_ai_output_as_advice_not_executed_plan(monkeypatch):
    _patch_db(monkeypatch, [CACHED_ROW])
    captured = {}
    logs = []

    class FakeAI:
        def engagement_verdict_for_known_profile(self, **kwargs):
            return {"success": True, "engagement": {
                "relevant": True, "follow": True, "comment": False, "like": True,
                "score": 0.8, "reason": "adjacent",
            }}

    engine_cls = _install_profile_hook(
        monkeypatch,
        FakeAI(),
        {"profileAnalysis": True, "accountNiche": "beauty_wellness", "relevanceGating": GATING},
        captured,
        log=lambda level, message: logs.append((level, message)),
    )

    engine_cls._perform_interactions_on_profile(object(), "known", {}, {})

    advice_logs = [message for _, message in logs if "avis IA @known" in message]
    assert len(advice_logs) == 1
    assert "recommande follow, like" in advice_logs[0]
    assert "plan final est calculé ensuite" in advice_logs[0]


def test_cached_profile_skips_verdict_when_gating_off(monkeypatch):
    # Without gating there is nothing to enforce — don't spend tokens on cached profiles.
    _patch_db(monkeypatch, [CACHED_ROW])
    captured = {}

    class FakeAI:
        def engagement_verdict_for_known_profile(self, **kwargs):
            raise AssertionError("must not be called when gating is off")

    engine_cls = _install_profile_hook(
        monkeypatch, FakeAI(), {"profileAnalysis": True, "accountNiche": "beauty_wellness"}, captured,
    )
    profile_data = {}
    result = engine_cls._perform_interactions_on_profile(object(), "known", {}, profile_data)

    assert result == "performed"
    assert "ai_engagement" not in captured["profile_data"]


def test_cached_profile_fails_open_when_verdict_errors(monkeypatch):
    # Historic behaviour preserved: verdict failure -> no verdict on profile_data -> engine
    # passthrough (fail-open), and the interaction still runs.
    _patch_db(monkeypatch, [CACHED_ROW])
    captured = {}

    class FakeAI:
        def engagement_verdict_for_known_profile(self, **kwargs):
            return {"success": False, "error": "model hiccup"}

    engine_cls = _install_profile_hook(
        monkeypatch, FakeAI(),
        {"profileAnalysis": True, "accountNiche": "beauty_wellness", "relevanceGating": GATING},
        captured,
    )
    profile_data = {}
    result = engine_cls._perform_interactions_on_profile(object(), "known", {}, profile_data)

    assert result == "performed"
    assert "ai_engagement" not in captured["profile_data"]


def test_decide_mode_sends_a_counter_not_read_as_unknown(monkeypatch):
    # A counter the visit could not read reaches the decision as null, as its other absent facts.
    _patch_db(monkeypatch, [CACHED_ROW])
    captured = {}

    class FakeAI:
        def engagement_verdict_for_known_profile(self, **kwargs):
            return {"success": True, "engagement": {
                "relevant": True, "follow": True, "comment": False, "like": True,
                "score": 0.9, "reason": "strong",
                "relevance_tier": "direct", "evidence": "Same professional niche",
            }}

    response = {
        "ok": True,
        "plan": {"likes": 1, "follow": True},
        "decision": {"dryRun": True, "score": 0.9, "reason": "strong", "notes": []},
    }

    def decide(facts):
        captured["facts"] = facts
        return response

    engine_cls = _install_profile_hook(
        monkeypatch,
        FakeAI(),
        {
            "profileAnalysis": True,
            "accountNiche": "beauty_wellness",
            "decision": {"mode": "decide", "dryRun": True},
        },
        captured,
        decision_provider=decide,
    )
    profile_data = {"followers_count": None, "following_count": 900, "posts_count": None}

    engine_cls._perform_interactions_on_profile(
        object(),
        "known",
        {
            "max_likes_per_profile": 3,
            "max_comments_per_profile": 0,
            "max_stories_per_profile": 0,
            "max_story_likes_per_profile": 0,
        },
        profile_data,
    )

    assert captured["facts"]["profile"]["followersCount"] is None
    assert captured["facts"]["profile"]["followingCount"] == 900
    assert captured["facts"]["profile"]["postsCount"] is None


def test_decide_mode_requests_front_plan_for_cached_profile(monkeypatch):
    _patch_db(monkeypatch, [CACHED_ROW])
    captured = {}

    class FakeAI:
        def engagement_verdict_for_known_profile(self, **kwargs):
            return {"success": True, "engagement": {
                "relevant": True, "follow": True, "comment": False, "like": True,
                "score": 0.9, "reason": "strong",
                "relevance_tier": "direct", "evidence": "Same professional niche",
            }}

    response = {
        "ok": True,
        "plan": {"likes": 1, "follow": True},
        "decision": {"dryRun": True, "score": 0.9, "reason": "strong", "notes": []},
    }

    def decide(facts):
        captured["facts"] = facts
        return response

    engine_cls = _install_profile_hook(
        monkeypatch,
        FakeAI(),
        {
            "profileAnalysis": True,
            "accountNiche": "beauty_wellness",
            "decision": {"mode": "decide", "dryRun": True},
        },
        captured,
        decision_provider=decide,
    )
    profile_data = {"followers_count": 120, "following_count": 900, "posts_count": 42}

    engine_cls._perform_interactions_on_profile(
        object(),
        "known",
        {
            "max_likes_per_profile": 3,
            "max_comments_per_profile": 0,
            "max_stories_per_profile": 0,
            "max_story_likes_per_profile": 0,
        },
        profile_data,
    )

    assert captured["facts"]["profile"]["followersCount"] == 120
    assert captured["facts"]["engagement"]["relevanceTier"] == "direct"
    assert captured["facts"]["engagement"]["evidence"] == "Same professional niche"
    assert captured["facts"]["limits"]["maxCommentsPerProfile"] == 0
    assert captured["facts"]["limits"]["maxStoriesPerProfile"] == 0
    assert captured["facts"]["limits"]["maxStoryLikesPerProfile"] == 0
    assert captured["profile_data"]["ai_agent_decision"]["mode"] == "decide"


def test_decide_mode_sends_fresh_classification_facts_to_front(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        "taktik.core.social_media.instagram.workflows.common.ai_hooks._load_cached_qualification",
        lambda _username: None,
    )

    class Screenshot:
        def save(self, *_args, **_kwargs):
            return None

    class Device:
        def screenshot(self):
            return Screenshot()

    class FakeAI:
        def classify_profile_niche(self, **_kwargs):
            return {
                "success": True,
                "classification": {
                    "niche_category": "arts",
                    "niche": "Filmmaking & Cinematography",
                    "engagement": {
                        "relevant": True,
                        "relevance_tier": "direct",
                        "evidence": "Explicit filmmaker profession",
                        "follow": True,
                        "comment": False,
                        "like": True,
                        "score": 0.9,
                        "reason": "Direct cinema match",
                    },
                },
            }

    def decide(facts):
        captured["facts"] = facts
        return {
            "ok": True,
            "plan": {"likes": 1, "follow": False},
            "decision": {
                "dryRun": True,
                "score": 0.9,
                "reason": "Direct cinema match",
                "notes": [],
            },
        }

    from taktik.core.social_media.instagram.actions.base.base_business.interaction_engine import (
        InteractionEngineMixin,
    )

    def fake_perform(self_engine, username, config, profile_data=None):
        captured["profile_data"] = profile_data
        return "performed"

    monkeypatch.setattr(
        InteractionEngineMixin,
        "_perform_interactions_on_profile",
        fake_perform,
    )
    monkeypatch.setattr(
        "taktik.core.social_media.instagram.workflows.common.ai_hooks.IPCEmitter.emit_action",
        staticmethod(lambda *a, **k: None),
    )
    monkeypatch.setattr(
        "taktik.core.social_media.instagram.workflows.common.ai_hooks.IPCEmitter.emit_profile_classification",
        staticmethod(lambda *a, **k: None),
    )

    install_instagram_ai_hooks(
        ai=FakeAI(),
        ai_config={
            "profileAnalysis": True,
            "decision": {"mode": "decide", "dryRun": True},
        },
        device=Device(),
        log=lambda *a: None,
        decision_provider=decide,
    )

    profile_data = {
        "followers_count": 433,
        "following_count": 998,
        "posts_count": 4,
    }
    result = InteractionEngineMixin._perform_interactions_on_profile(
        object(),
        "direct_filmmaker",
        {"max_likes_per_profile": 3},
        profile_data,
    )

    assert result == "performed"
    assert captured["facts"]["profile"]["niche"] == "Filmmaking & Cinematography"
    assert captured["facts"]["profile"]["nicheCategory"] == "arts"
    assert captured["facts"]["engagement"]["relevanceTier"] == "direct"
    assert captured["profile_data"]["ai_niche"] == "Filmmaking & Cinematography"
    assert captured["profile_data"]["ai_niche_category"] == "arts"


def test_decide_response_without_metadata_inherits_configured_dry_run(monkeypatch):
    _patch_db(monkeypatch, [CACHED_ROW])
    captured = {}

    class FakeAI:
        def engagement_verdict_for_known_profile(self, **kwargs):
            return {"success": True, "engagement": {
                "relevant": True, "follow": True, "comment": False, "like": True,
                "score": 0.9, "reason": "strong",
            }}

    engine_cls = _install_profile_hook(
        monkeypatch,
        FakeAI(),
        {
            "profileAnalysis": True,
            "decision": {"mode": "decide", "dryRun": False},
        },
        captured,
        decision_provider=lambda _facts: {"ok": False, "error": "timeout"},
    )

    engine_cls._perform_interactions_on_profile(object(), "known", {}, {})

    decision = captured["profile_data"]["ai_agent_decision"]
    assert decision["ok"] is False
    assert decision["decision"]["dryRun"] is False


# ---------------------------------------------------------------------------
# The engagement verdict follows the MODE, on both paths
# ---------------------------------------------------------------------------
# Three automation modes exist (`InstagramAiDecisionMode`): off = manual,
# enrich = AI qualification, decide = autonomous. The relevance verdict answers "is this
# profile worth engaging FOR THE OPERATED ACCOUNT" — a question only the autonomous mode
# asks. In manual and qualification runs the operator drives the interactions; a beauty
# account visiting an entertainment profile scores 0 and nobody acts on it. The vision path
# used to ask for it unconditionally while the cached path already gated it, so the two
# disagreed and every qualification run paid ~980 prompt + ~70 completion tokens per profile
# for an answer nobody read.

def _vision_ai(captured):
    class FakeAI:
        def classify_profile_niche(self, **kwargs):
            captured["classify_kwargs"] = kwargs
            return {"success": True, "classification": {
                "niche": "Hair & Nail Art", "niche_category": "beauty_wellness",
                "engagement": {"relevant": True, "score": 0.8, "reason": "adjacent"},
            }}

    return FakeAI()


class _ScreenshotDevice:
    """The vision path takes a screenshot before classifying; without one it silently
    falls into the hook's except branch and never calls the model at all."""

    class _Shot:
        def save(self, *_args, **_kwargs):
            return None

    def screenshot(self):
        return self._Shot()


def _run_vision_path(monkeypatch, ai_config, captured):
    _patch_db(monkeypatch, [])  # nothing cached -> the vision path runs
    monkeypatch.setattr(
        "taktik.core.social_media.instagram.workflows.common.ai_hooks.IPCEmitter"
        ".emit_profile_classification",
        staticmethod(lambda *a, **k: None),
    )
    engine_cls = _install_profile_hook(
        monkeypatch, _vision_ai(captured), ai_config, captured, device=_ScreenshotDevice(),
    )
    engine_cls._perform_interactions_on_profile(object(), "fresh", {}, {})


def test_qualification_run_does_not_pay_for_a_verdict_nobody_uses(monkeypatch):
    """enrich / off: classify and store the profile, do not score it against our niche."""
    captured = {}
    _run_vision_path(
        monkeypatch,
        {"profileAnalysis": True, "accountNiche": "beauty_wellness"},
        captured,
    )
    assert captured["classify_kwargs"]["include_engagement"] is False


def test_autonomous_run_asks_for_the_verdict(monkeypatch):
    """decide: the bot chooses whether to interact, so the score is what it decides on."""
    captured = {}
    _run_vision_path(
        monkeypatch,
        {"profileAnalysis": True, "accountNiche": "beauty_wellness",
         "decision": {"mode": "decide"}},
        captured,
    )
    assert captured["classify_kwargs"]["include_engagement"] is True


def test_explicit_gating_asks_for_the_verdict_too(monkeypatch):
    """Gating on (dry-run included) means the verdict is watched or enforced — compute it."""
    captured = {}
    _run_vision_path(
        monkeypatch,
        {"profileAnalysis": True, "accountNiche": "beauty_wellness", "relevanceGating": GATING},
        captured,
    )
    assert captured["classify_kwargs"]["include_engagement"] is True


def test_both_paths_agree_on_when_the_verdict_is_wanted(monkeypatch):
    """The regression that mattered: vision and cached must apply the SAME condition."""
    for ai_config, expected in (
        ({"profileAnalysis": True}, False),
        ({"profileAnalysis": True, "relevanceGating": GATING}, True),
        ({"profileAnalysis": True, "decision": {"mode": "decide"}}, True),
    ):
        vision = {}
        _run_vision_path(monkeypatch, ai_config, vision)

        cached = {}
        asked = {"verdict": False}

        class CachedAI:
            def engagement_verdict_for_known_profile(self, **kwargs):
                asked["verdict"] = True
                return {"success": False, "error": "unused"}

            def request_decision(self, *a, **k):
                return None

        _patch_db(monkeypatch, [CACHED_ROW])
        engine_cls = _install_profile_hook(monkeypatch, CachedAI(), ai_config, cached)
        engine_cls._perform_interactions_on_profile(object(), "known", {}, {})

        assert vision["classify_kwargs"]["include_engagement"] is expected
        assert asked["verdict"] is expected, f"paths disagree for {ai_config}"


# --- The comment hook: the two locks, from one reading of the post, failing closed ---

class _FramedScroll:
    """Stand-in scroll_actions: a framed post whose caption carries UI chrome."""

    def __init__(self, caption, header_desc="jane_doe a publié un(e) photo le 16 juillet"):
        self._caption = caption
        self._header_desc = header_desc
        self._last_reveal_scroll_px = 0
        self.readings = 0

    def expand_caption_if_truncated(self):
        return False

    def current_caption_text(self):
        return self._caption

    def framed_post_context(self):
        return {
            "header_desc": self._header_desc,
            "author": self._header_desc.split(" ", 1)[0],
            "header_bounds": (0, 136, 1080, 190),
            "buttons_bounds": (0, 1550, 1080, 1620),
            "caption_text": self._caption,
            "caption_bounds": (0, 1400, 1080, 1500),
            "window_bottom": 1700,
        }

    def read_framed_caption(self):
        """The one reading of a caption (`PostReadingMixin.read_framed_caption`): nothing to expand here."""
        self.readings += 1
        return {**self.framed_post_context(), "reframed": True}

    def framed_post_identity(self):
        return self._header_desc


class _CroppableShot:
    size = (1080, 1920)

    def crop(self, _box):
        return self

    def save(self, *_args, **_kwargs):
        return None


FRENCH_ACCOUNT = {"smartComments": True, "postAnalysis": False,
                  "accountProfile": {"niche": "Cinema", "language": "fr"}}


def _install_comment_hook(monkeypatch, ai, captured, ai_config=None, recent=()):
    """The AI comment hook installed on `ai`; what the action published, the `comment_skip` stages
    said and the prompt captures written go to `captured`."""
    from taktik.core.social_media.instagram.services.comment.action import (
        CommentAction,
    )
    import taktik.core.social_media.instagram.workflows.common.ai_hooks as ai_hooks

    def original_comment(*_args, **kwargs):
        captured["posted"] = kwargs
        return {"commented": True, "success": True, "errors": 0, "comment_text": kwargs.get("comment_text")}

    def emit_action(kind, _username, data=None, *_a, **_k):
        if kind == "comment_skip":
            captured.setdefault("skips", []).append(data["stage"])

    monkeypatch.setattr(CommentAction, "comment_on_post", original_comment)
    monkeypatch.setattr(ai_hooks.IPCEmitter, "emit_action", staticmethod(emit_action))
    monkeypatch.setattr(ai_hooks.InstagramPostedComments, "recent_texts",
                        staticmethod(lambda account_id=None, limit=12: list(recent)))
    monkeypatch.setattr(ai_hooks, "_record_prompt_capture",
                        lambda *a, **k: captured.setdefault("captures", []).append(k) or 7)

    class Device:
        def screenshot(self):
            return _CroppableShot()

    install_instagram_ai_hooks(ai=ai, ai_config=ai_config or FRENCH_ACCOUNT, device=Device(), language="fr",
                               log=lambda *_a: None)
    return CommentAction


def _post(caption, **extra):
    from types import SimpleNamespace

    return SimpleNamespace(scroll_actions=_FramedScroll(caption), _get_account_id=lambda: None, **extra)


def test_the_post_is_judged_then_written_from_one_reading(monkeypatch):
    from unit.ai_comment_models import block_texts, two_locks, written
    from taktik.core.ai.openrouter_policy import MODEL_COMMENT_DECISION, MODEL_COMMENT_WRITING

    captured = {}
    ai, models = two_locks(written(anchor="Tournage du clip", comment="Ce tournage du clip à Lyon donne envie"))
    action_cls = _install_comment_hook(monkeypatch, ai, captured, recent=["Le rendu est top"])
    host = _post("jane_doe Tournage du clip hier soir à Lyon moins")

    result = action_cls.comment_on_post(host, username="jane_doe")

    assert result.get("commented") is True
    assert models.models() == [MODEL_COMMENT_DECISION, MODEL_COMMENT_WRITING]
    assert host.scroll_actions.readings == 1, "the caption is read once for both locks"
    decision, writer = models.calls
    # The caption reached both models CLEANED: no glued handle, no trailing collapse word.
    assert '"Tournage du clip hier soir à Lyon"' in decision["user"]
    assert '"Tournage du clip hier soir à Lyon"' in writer["user"]
    # Publish label from the header content-desc reached the temporal anchor.
    assert "16 juillet" in writer["user"]
    # The account's recent comments reached the anti-tic guard.
    assert "Le rendu est top" in models.writer_system()
    # Both locks answer the same stable half, in the language the comment will be written in.
    assert block_texts(decision["system"])[0] == block_texts(writer["system"])[0]
    assert captured["posted"]["comment_text"] == "Ce tournage du clip à Lyon donne envie"
    assert captured["posted"]["ai_metadata"]["model"] == MODEL_COMMENT_WRITING
    meta = captured["captures"][0]["meta"]
    assert meta["decision_model"] == MODEL_COMMENT_DECISION
    assert meta["anchor_source"] == "caption"


def test_a_post_the_first_lock_declines_gets_no_writer(monkeypatch):
    from unit.ai_comment_models import DECISION_OTHER, two_locks
    from taktik.core.ai.openrouter_policy import MODEL_COMMENT_DECISION

    captured = {}
    ai, models = two_locks(decision_answer=DECISION_OTHER)
    action_cls = _install_comment_hook(monkeypatch, ai, captured)

    result = action_cls.comment_on_post(_post("jane_doe Une pensée pour notre ami parti trop tôt"),
                                        username="jane_doe", custom_comments=["Superbe photo"])

    assert result["skipped"] is True and result["skip_reason"] == "Un hommage à un défunt."
    assert models.models() == [MODEL_COMMENT_DECISION]
    assert captured["skips"] == ["post_declined"]
    assert "posted" not in captured, "no custom comment in place of the AI's"


def test_a_post_of_sexual_content_is_said_as_such(monkeypatch):
    from unit.ai_comment_models import DECISION_ADULT, two_locks

    captured = {}
    ai, models = two_locks(decision_answer=DECISION_ADULT)
    action_cls = _install_comment_hook(monkeypatch, ai, captured)

    result = action_cls.comment_on_post(_post("jane_doe Nouvelle séance photo"), username="jane_doe")

    assert result["skipped"] is True
    assert captured["skips"] == ["post_adult"]
    assert len(models.calls) == 1 and "posted" not in captured


def test_the_first_lock_s_language_vetoes_a_post_whose_caption_says_nothing(monkeypatch):
    import json

    from unit.ai_comment_models import two_locks

    captured = {}
    dutch = json.dumps({"should_comment": True, "refusal": "", "post_language": "nl",
                        "decision_reason": "Een mooie winkel."})
    ai, models = two_locks(decision_answer=dutch)
    action_cls = _install_comment_hook(monkeypatch, ai, captured)

    result = action_cls.comment_on_post(_post("jane_doe"), username="jane_doe")

    assert result["skipped"] is True
    assert captured["skips"] == ["post_language"]
    assert len(models.calls) == 1, "no comment written in a language the account does not speak"


def test_a_writer_that_fails_leaves_the_post_without_comment(monkeypatch):
    from unit.ai_comment_models import two_locks

    captured = {}
    ai, models = two_locks({"success": False, "error": "provider down"})
    action_cls = _install_comment_hook(monkeypatch, ai, captured)

    result = action_cls.comment_on_post(_post("jane_doe Tournage du clip hier soir à Lyon"),
                                        username="jane_doe", custom_comments=["Superbe photo"])

    assert result["skipped"] is True
    assert captured["skips"] == ["writer_failed"]
    assert "posted" not in captured, "no custom comment in place of the AI's"


def test_a_writer_that_raises_is_said_and_never_replaced(monkeypatch):
    from unit.ai_comment_models import two_locks

    captured = {}
    ai, models = two_locks()

    def broken(*_args, **_kwargs):
        raise RuntimeError("socket closed")

    ai.generate_smart_comment = broken
    action_cls = _install_comment_hook(monkeypatch, ai, captured)

    result = action_cls.comment_on_post(_post("jane_doe Tournage du clip hier soir à Lyon"),
                                        username="jane_doe", custom_comments=["Superbe photo"])

    assert result["skipped"] is True
    assert captured["skips"] == ["writer_failed"]
    assert "posted" not in captured, "no custom comment in place of the AI's"


def test_comment_models_never_measured_read_nothing_and_pay_nothing(monkeypatch):
    from unit.ai_comment_models import two_locks

    captured = {}
    ai, models = two_locks(provider="anthropic")
    action_cls = _install_comment_hook(monkeypatch, ai, captured)
    host = _post("jane_doe Tournage du clip hier soir à Lyon")

    result = action_cls.comment_on_post(host, username="jane_doe")

    assert result["skipped"] is True
    assert captured["skips"] == ["models_unmeasured"]
    assert models.calls == [] and host.scroll_actions.readings == 0


def test_a_post_judged_in_the_walk_is_written_without_a_second_judgement(monkeypatch):
    from unit.ai_comment_models import two_locks
    from taktik.core.ai.openrouter_policy import MODEL_COMMENT_DECISION, MODEL_COMMENT_WRITING
    from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration

    captured = {}
    ai, models = two_locks()
    action_cls = _install_comment_hook(monkeypatch, ai, captured)
    host = _post("jane_doe Tournage du clip hier soir à Lyon")

    prepared = LikeOrchestration.judge_post_before_comment(host, "jane_doe")
    result = action_cls.comment_on_post(host, username="jane_doe", prepared_comment=prepared)

    assert result.get("commented") is True
    assert models.models() == [MODEL_COMMENT_DECISION, MODEL_COMMENT_WRITING]
    assert host.scroll_actions.readings == 1


def test_a_post_that_moved_after_its_judgement_gets_no_comment(monkeypatch):
    from unit.ai_comment_models import two_locks
    from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration

    captured = {}
    ai, models = two_locks()
    action_cls = _install_comment_hook(monkeypatch, ai, captured)
    host = _post("jane_doe Tournage du clip hier soir à Lyon")
    prepared = LikeOrchestration.judge_post_before_comment(host, "jane_doe")
    host.scroll_actions._header_desc = "john_doe a publié un(e) photo le 2 août"

    result = action_cls.comment_on_post(host, username="jane_doe", prepared_comment=prepared)

    assert result["skipped"] is True
    assert captured["skips"] == ["post_changed"]
    assert len(models.calls) == 1, "judged once, never written"


def test_a_judgement_that_raises_is_said_and_never_stops_the_walk(monkeypatch):
    from unit.ai_comment_models import two_locks
    from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration

    captured = {}
    ai, _models = two_locks()

    def broken(*_args, **_kwargs):
        raise RuntimeError("caption reader lost")

    action_cls = _install_comment_hook(monkeypatch, ai, captured)
    host = _post("jane_doe Tournage du clip hier soir à Lyon")
    host.scroll_actions.read_framed_caption = broken
    monkeypatch.setattr(
        "taktik.core.social_media.instagram.workflows.common.ai_hooks.excluded_terms_of", broken)

    prepared = LikeOrchestration.judge_post_before_comment(host, "jane_doe")

    assert prepared.skip_stage == "decision_failed" and prepared.leave_profile is False
    assert captured["skips"] == ["decision_failed"]
    assert action_cls.comment_on_post is not None


def test_an_italian_caption_is_not_commented_by_a_french_account(monkeypatch):
    """The image guard only speaks when the caption says nothing. An Italian caption used to
    SAY something — French, with confidence ("la", "un", the grave accents) — so the guard
    stood aside and the French account wrote a French comment under an Italian post."""
    from unit.ai_comment_models import two_locks

    captured = {}
    ai, models = two_locks()
    action_cls = _install_comment_hook(monkeypatch, ai, captured)
    host = _post("jane_doe La nuova collezione è finalmente arrivata, venite a trovarci in negozio sabato "
                 "con tutti gli amici")

    result = action_cls.comment_on_post(host, username="jane_doe")

    assert result["skipped"] is True
    assert captured["skips"] == ["caption_language"]
    assert models.calls == [], "no model paid for a post in a language the account does not speak"


def test_an_account_without_a_known_language_does_not_comment_a_spanish_post(monkeypatch):
    """No persona, so no account language: the account follows a French or English caption and
    stays silent under any other, like on TikTok."""
    from unit.ai_comment_models import two_locks

    captured = {}
    ai, models = two_locks()
    action_cls = _install_comment_hook(monkeypatch, ai, captured,
                                       ai_config={"smartComments": True, "postAnalysis": False})
    host = _post("jane_doe Nuestra nueva colección ya está disponible, ven a verla a la tienda este sábado")

    result = action_cls.comment_on_post(host, username="jane_doe")

    assert result["skipped"] is True
    assert models.calls == []
    assert "posted" not in captured


def test_a_comment_written_in_another_language_than_asked_is_skipped_not_replaced(monkeypatch):
    """Audit of October 2026: a French account under English captions, the prompt asking English,
    the model writing French. The generator refuses that comment; the hook then skips the post,
    and never falls back on the custom comments."""
    from unit.ai_comment_models import two_locks, written
    from unit.ai_written_texts import FRENCH_WHERE_ENGLISH_WAS_ASKED

    captured = {}
    french = FRENCH_WHERE_ENGLISH_WAS_ASKED[1]
    ai, models = two_locks(written(anchor="Golden hour", comment=french, safe_comment=french))
    action_cls = _install_comment_hook(monkeypatch, ai, captured)
    host = _post("jane_doe Golden hour over the harbour, shot on film last weekend")

    result = action_cls.comment_on_post(host, username="jane_doe", custom_comments=["Superbe photo"])

    assert "Write in English" in models.writer_system()
    assert result["skipped"] is True and "fr" in result["skip_reason"]
    assert captured["skips"] == ["comment_language"]
    assert "posted" not in captured, "no text in another language, and no custom comment in its place"


def test_a_french_account_does_not_answer_a_german_comment_in_a_thread(monkeypatch):
    """Same rule for a reply as for a comment: {account language, English}. A German comment
    used to come back None, and the reply was written in the account's own language."""
    from taktik.core.social_media.instagram.workflows.automation.post_url.workflow import (
        PostUrlBusiness,
    )

    asked = []

    class FakeAI:
        comment_models_measured = True
        provider = "openrouter"

        def generate_comment_reply(self, **kwargs):
            asked.append(kwargs)
            return {"success": True, "should_reply": True, "reply": "Merci beaucoup !"}

    _install_comment_hook(monkeypatch, FakeAI(), {})
    writer = PostUrlBusiness.in_thread_reply_writer

    assert writer("someone", "Wunderschöne Bilder, wir waren auch letzte Woche dort und es war toll") is None
    assert asked == []
    assert writer("someone", "Magnifique lumière, on y était aussi la semaine dernière")["language"] == "fr"


def test_no_context_at_all_is_skipped_not_invented(monkeypatch):
    from types import SimpleNamespace

    from unit.ai_comment_models import two_locks

    captured = {}
    ai, models = two_locks()
    action_cls = _install_comment_hook(monkeypatch, ai, captured)
    # No scroll_actions at all: no framed post, no caption -> no picture to show the models.
    result = action_cls.comment_on_post(SimpleNamespace(), username="_jimmy_demo")

    assert result["skipped"] is True
    assert captured["skips"] == ["missing_context"]
    assert models.calls == [] and "posted" not in captured


# --- The account's excluded terms: no AI paid for a profile or a post they leave out ---

def test_a_profile_left_out_by_the_excluded_terms_costs_no_profile_analysis(monkeypatch):
    from types import SimpleNamespace

    from taktik.core.shared.filtering.excluded_terms import ExcludedTerms

    _patch_db(monkeypatch, [])
    captured = {}

    class FakeAI:
        def classify_profile_niche(self, **kwargs):
            captured["paid"] = True
            return {"success": False}

    device = SimpleNamespace(screenshot=lambda: _CroppableShot())
    engine_cls = _install_profile_hook(monkeypatch, FakeAI(), {"profileAnalysis": True}, captured, device=device)
    engine = SimpleNamespace(session_manager=SimpleNamespace(excluded_terms=ExcludedTerms(profile_terms=("zorvak",))))

    result = engine_cls._perform_interactions_on_profile(engine, "leazorvak", {}, {"username": "leazorvak"})

    assert result == "performed", "the engine says it and makes no gesture"
    assert "paid" not in captured, "a profile left out was sent to the AI"


def test_a_post_left_out_by_the_excluded_terms_gets_no_comment_written(monkeypatch):
    from types import SimpleNamespace

    from unit.ai_comment_models import two_locks
    from taktik.core.shared.filtering.excluded_terms import ExcludedTerms
    import taktik.core.social_media.instagram.actions.base.base_business.term_exclusion as term_exclusion

    captured = {}
    said = []
    monkeypatch.setattr(term_exclusion.IPCEmitter, "emit_term_exclusion", staticmethod(lambda *a: said.append(a)))
    ai, models = two_locks()
    action_cls = _install_comment_hook(monkeypatch, ai, captured)
    host = _post("jane_doe Tournage du clip Zorvak hier soir moins",
                 session_manager=SimpleNamespace(excluded_terms=ExcludedTerms(post_terms=("zorvak",))))

    result = action_cls.comment_on_post(host, username="jane_doe")

    assert result["commented"] is False
    assert models.calls == [] and "posted" not in captured
    assert said == [("post_excluded_term", "jane_doe", "zorvak", "caption")]
    assert captured["skips"] == ["excluded_terms"]


# --- The judge follows the run's AI, its comments on or off ---
# A post the Feed likes, or a post of a profile the walk comments with the operator's text, is judged
# by the first lock once the run's AI is on. Only the AI writing of the comment waits for `smartComments`.


def test_the_judge_is_installed_with_the_ai_even_when_its_comments_are_off(monkeypatch):
    from unit.ai_comment_models import two_locks
    from taktik.core.ai.openrouter_policy import MODEL_COMMENT_DECISION
    from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration

    captured = {}
    ai, models = two_locks()
    action_cls = _install_comment_hook(monkeypatch, ai, captured, ai_config={**FRENCH_ACCOUNT, "smartComments": False})

    assert action_cls.comment_on_post.__name__ == "original_comment", \
        "the AI writes no comment when its comments are off"
    prepared = LikeOrchestration.judge_post_before_comment(_post("jane_doe Tournage du clip hier soir à Lyon"),
                                                           "jane_doe")

    assert prepared.skip_stage is None
    assert models.models() == [MODEL_COMMENT_DECISION], "judged, nothing written"


def test_without_an_ai_service_no_judge_is_installed(monkeypatch):
    from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration

    monkeypatch.setattr(LikeOrchestration, "judge_post_before_comment", None)
    logs = []

    class Device:
        def screenshot(self):
            return _CroppableShot()

    install_instagram_ai_hooks(ai=None, ai_config={**FRENCH_ACCOUNT, "smartComments": False}, device=Device(),
                               language="fr", log=lambda level, message: logs.append((level, message)))

    assert LikeOrchestration.judge_post_before_comment is None
    assert [message for level, message in logs if level == "warning"] == [], "a judge was tried without an AI"


# --- A judge that cannot judge is not exposed ---
# Comment models nobody measured at the provider: the judge would refuse every post (`models_unmeasured`).
# It is then not exposed to the walk nor to the Feed: a profile's posts get their custom comments as without
# the AI, and the Feed refuses to start. The AI comment hook keeps it in hand and says why it writes nothing.


def test_an_unmeasured_judge_is_not_exposed_and_the_custom_comments_stay(monkeypatch):
    from unit.ai_comment_models import two_locks
    from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration

    captured = {}
    ai, models = two_locks(provider="anthropic")
    action_cls = _install_comment_hook(monkeypatch, ai, captured, ai_config={**FRENCH_ACCOUNT, "smartComments": False})

    assert LikeOrchestration.judge_post_before_comment is None, "a judge that refuses every post was exposed"
    action_cls.comment_on_post(_post("jane_doe Tournage du clip hier soir à Lyon"), username="jane_doe",
                               custom_comments=["Superbe photo"])

    assert captured["posted"]["custom_comments"] == ["Superbe photo"]
    assert models.calls == [], "a decision was asked"


def test_unmeasured_ai_comments_write_nothing_and_never_fall_back_on_the_custom_ones(monkeypatch):
    from unit.ai_comment_models import two_locks
    from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration

    captured = {}
    ai, models = two_locks(provider="anthropic")
    action_cls = _install_comment_hook(monkeypatch, ai, captured)

    assert LikeOrchestration.judge_post_before_comment is None
    result = action_cls.comment_on_post(_post("jane_doe Tournage du clip hier soir à Lyon"), username="jane_doe",
                                        custom_comments=["Superbe photo"])

    assert result["skipped"] is True
    assert captured["skips"] == ["models_unmeasured"]
    assert "posted" not in captured, "a custom comment stood in for the AI's"
    assert models.calls == []
