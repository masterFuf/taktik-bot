"""D1 regression — the `min_likes_per_profile` threshold must only gate the LIKE,
never short-circuit the follow / story blocks.

Before the fix, a failed/empty like (0 posts liked < min_likes) made
`_perform_interactions_on_profile` return early, so on EVERY workflow using the shared
interaction engine (target, hashtag, post_url, feed, notifications) the bot also stopped
following AND stopped watching stories. Users reported "interactions enabled but it never
interacts" — this locks the behaviour.
"""

import pytest

from taktik.core.social_media.instagram.actions.base.base_business.interaction_engine import (
    InteractionEngineMixin,
)
from taktik.core.social_media.instagram.actions.base.base_business.config_parsing import (
    ConfigParsingMixin,
)


class _Logger:
    def __init__(self):
        self.infos = []
        self.errors = []

    def debug(self, *a, **k):
        pass

    def info(self, *a, **k):
        self.infos.append(str(a[0]) if a else "")

    def error(self, *a, **k):
        self.errors.append(str(a[0]) if a else "")

    def warning(self, *a, **k):
        self.infos.append(str(a[0]) if a else "")


class _LikeBusiness:
    def __init__(self, posts_liked=0, posts_commented=0):
        self._result = {'posts_liked': posts_liked, 'posts_commented': posts_commented}
        self.calls = 0

    def like_profile_posts(self, *a, **k):
        self.calls += 1
        return self._result


class _ClickActions:
    def __init__(self, follow_ok=True, follow_state='follow'):
        self.follow_ok = follow_ok
        self.follow_state = follow_state
        self.follow_calls = 0

    def follow_user(self, username):
        self.follow_calls += 1
        return self.follow_ok

    def get_follow_button_state(self):
        return self.follow_state


class _ScrollActions:
    """Humanized scroll stub: the engine scrolls back to the profile header (scroll_to_top)
    before any END-phase follow/story so the header isn't off-screen after the like flow."""
    def __init__(self):
        self.to_top_calls = 0
        self.to_top_kwargs = []

    def scroll_to_top(self, *a, **k):
        self.to_top_calls += 1
        self.to_top_kwargs.append(k)
        stop_condition = k.get('stop_condition')
        return bool(stop_condition()) if stop_condition else True


class _DetectionActions:
    """Story detection stub: the engine detects an unseen profile story (with a settle retry)
    on arrival before scheduling a story phase. `has_story` drives whether a story exists."""
    def __init__(self, has_story=True):
        self.has_story = has_story
        self.detect_calls = 0

    def has_unseen_profile_story(self, *a, **k):
        self.detect_calls += 1
        return self.has_story


class _Engine(InteractionEngineMixin, ConfigParsingMixin):
    """Minimal harness: real decision (ConfigParsingMixin) + real engine, stubbed device IO."""

    def __init__(self, like_business, click_actions, story_result=None):
        self.logger = _Logger()
        self.like_business = like_business
        self.click_actions = click_actions
        self.scroll_actions = _ScrollActions()
        self.detection_actions = _DetectionActions(has_story=story_result is not None)
        self._story_result = story_result
        self.follow_events = []
        self.like_events = []
        self.recorded = []
        self.popups = 0

    def _emit_like_event(self, *a, **k):
        self.like_events.append(a)

    def _emit_follow_event(self, *a, **k):
        self.follow_events.append(a)

    def _record_action(self, *a, **k):
        self.recorded.append(a)

    def _handle_follow_suggestions_popup(self):
        self.popups += 1

    def _recover_from_blocking_modal(self, *a, **k):
        # Device IO stub: production composes ModalRecoveryMixin; here the screen is always clean.
        return None

    def _view_stories_on_current_profile(self, username, do_story_like=False,
                                         max_story_likes=3, fallback_like_slot=-1, max_stories=3):
        return self._story_result


# Probabilities at 1.0 → percentage 100 → the random decision always plans the action.
def _cfg(**overrides):
    base = {
        'like_probability': 1.0,
        'follow_probability': 0.0,
        'comment_probability': 0.0,
        'story_probability': 0.0,
        'story_like_probability': 0.0,
        'min_likes_per_profile': 1,
    }
    base.update(overrides)
    return base


def test_follow_runs_even_when_like_yields_zero():
    like_biz = _LikeBusiness(posts_liked=0)
    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(like_biz, clicks)

    res = eng._perform_interactions_on_profile(
        'alice', _cfg(follow_probability=1.0), profile_data=None
    )

    assert like_biz.calls == 1  # like was attempted
    assert clicks.follow_calls == 1  # follow STILL executed despite 0 likes
    assert res['follows'] == 1
    assert res['actually_interacted'] is True


def test_story_watched_even_when_like_yields_zero():
    like_biz = _LikeBusiness(posts_liked=0)
    clicks = _ClickActions(follow_ok=False)
    eng = _Engine(like_biz, clicks, story_result={'stories_viewed': 2, 'stories_liked': 0})

    res = eng._perform_interactions_on_profile(
        'bob', _cfg(story_probability=1.0), profile_data=None
    )

    assert res['stories'] == 2  # stories STILL watched despite 0 likes
    assert res['actually_interacted'] is True


def test_like_only_below_threshold_is_not_an_interaction():
    # Original intent preserved: a like-only plan with too few posts is not "interacted".
    like_biz = _LikeBusiness(posts_liked=0)
    clicks = _ClickActions(follow_ok=False)
    eng = _Engine(like_biz, clicks)

    res = eng._perform_interactions_on_profile('carol', _cfg(), profile_data=None)

    assert clicks.follow_calls == 0
    assert res['follows'] == 0
    assert res['actually_interacted'] is False


def test_successful_like_counts_and_emits():
    like_biz = _LikeBusiness(posts_liked=2)
    clicks = _ClickActions(follow_ok=False)
    eng = _Engine(like_biz, clicks)

    res = eng._perform_interactions_on_profile('dave', _cfg(), profile_data=None)

    assert res['likes'] == 2
    assert res['actually_interacted'] is True
    assert len(eng.like_events) == 1  # IPC like event emitted


def test_header_recovery_uses_visible_follow_action_as_immediate_stop_proof():
    eng = _Engine(
        _LikeBusiness(posts_liked=1),
        _ClickActions(follow_ok=True, follow_state='follow'),
    )

    assert eng._ensure_profile_header_actions_visible(needs_follow=True) is True
    assert eng.scroll_actions.to_top_calls == 1
    assert eng.scroll_actions.to_top_kwargs[0]['max_attempts'] == 3


def test_engine_logs_the_final_executable_plan():
    """Le plan annonce est celui qui va REELLEMENT s'executer, story comprise."""
    eng = _Engine(_LikeBusiness(posts_liked=1), _ClickActions(follow_ok=True))

    eng._perform_interactions_on_profile(
        'erin',
        _cfg(like_probability=1.0, follow_probability=1.0, story_probability=1.0),
        profile_data=None,
    )

    final_logs = [message for message in eng.logger.infos if message.startswith('Plan final @erin:')]
    assert len(final_logs) == 1
    # Le nombre de likes est echantillonne entre min et max : le figer rendrait ce test
    # dependant d'un tirage, pas du comportement.
    assert 'follow=oui' in final_logs[0]
    assert 'likes=0' not in final_logs[0]
    # `story=non` alors que l'intention a ete tiree a 100 % : le profil n'en a pas.
    assert 'story=non, like_story=non' in final_logs[0]


def test_follow_seul_est_retire_quand_rien_dautre_ne_peut_atterrir():
    """Suivre un compte sans regarder une seule publication ni sa story ne ressemble a rien.

    Mesure sur 40 sessions reelles (2026-09-05) : un follow sur cinq partait ainsi. La cause
    n'etait pas le follow mais l'ordre des decisions -- les cinq des sont jetes AVANT d'avoir vu
    le profil, et `story_percentage: 100` sortait une intention « story » que 73 % des profils ne
    pouvaient pas honorer.
    """
    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(_LikeBusiness(posts_liked=0), clicks)

    res = eng._perform_interactions_on_profile(
        'frank',
        _cfg(like_probability=0.0, follow_probability=1.0, story_probability=1.0),
        profile_data=None,
    )

    assert clicks.follow_calls == 0
    assert res['follows'] == 0
    assert res['actually_interacted'] is False
    final_logs = [m for m in eng.logger.infos if m.startswith('Plan final @frank:')]
    assert final_logs == [
        'Plan final @frank: likes=0, follow=non, commentaires=0, '
        'story=non, like_story=non'
    ]


def _agent_decision(*, dry_run=False, ok=True):
    return {
        'mode': 'decide',
        'ok': ok,
        'plan': {
            'likes': 1,
            'follow': True,
            'comment': False,
            'maxComments': 0,
            'watchStory': False,
            'likeStory': False,
            'maxStorySlides': 0,
            'maxStoryLikes': 0,
        },
        'decision': {
            'dryRun': dry_run,
            'score': 0.91,
            'reason': 'strong match',
            'notes': ['strong match'],
        },
    }


def test_injected_decision_bypasses_probability_rolls():
    like_biz = _LikeBusiness(posts_liked=1)
    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(like_biz, clicks)
    eng._determine_interactions_from_config = lambda _config: (_ for _ in ()).throw(
        AssertionError('probability rolls must not run in decide mode')
    )

    result = eng._perform_interactions_on_profile(
        'agent_target',
        _cfg(
            like_probability=0.0,
            follow_probability=0.0,
            max_likes_per_profile=3,
        ),
        profile_data={'ai_agent_decision': _agent_decision()},
    )

    assert like_biz.calls == 1
    assert clicks.follow_calls == 1
    assert result['likes'] == 1
    assert result['follows'] == 1


def _plan_follow_with_story_only():
    """What the app's allocator plans when the verdict asks no like: follow, and the story."""
    decision = _agent_decision()
    decision['plan'].update(likes=0, watchStory=True, maxStorySlides=3)
    return decision


def test_injected_decision_never_follows_alone_when_the_profile_has_no_story():
    """The `decide` plan crosses the same availability rules as `off` and `enrich`.

    The app planned a follow and the story, no like; the profile has no story. The follow would be the
    only gesture on the profile: it falls, as rule 2 of `resolve_against_availability` says.
    """
    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(_LikeBusiness(posts_liked=0), clicks)  # no story on this profile

    result = eng._perform_interactions_on_profile(
        'no_story_target', _cfg(), profile_data={'ai_agent_decision': _plan_follow_with_story_only()},
    )

    assert clicks.follow_calls == 0
    assert result['follows'] == 0
    assert any(message.startswith('Plan final @no_story_target: likes=0, follow=non')
               for message in eng.logger.infos)


def test_injected_decision_never_follows_alone_on_a_profile_without_posts():
    """A like planned on a profile with no post lands nowhere: the follow would be alone."""
    clicks = _ClickActions(follow_ok=True)
    like_biz = _LikeBusiness(posts_liked=0)
    eng = _Engine(like_biz, clicks)

    result = eng._perform_interactions_on_profile(
        'empty_grid', _cfg(max_likes_per_profile=3),
        profile_data={'posts_count': 0, 'ai_agent_decision': _agent_decision()},
    )

    assert like_biz.calls == 0
    assert clicks.follow_calls == 0
    assert result['follows'] == 0


def test_injected_decision_still_follows_when_another_gesture_lands():
    """The rule drops a follow alone, never a follow that comes with a like."""
    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(_LikeBusiness(posts_liked=1), clicks)

    result = eng._perform_interactions_on_profile(
        'liked_and_followed', _cfg(max_likes_per_profile=3),
        profile_data={'posts_count': 40, 'ai_agent_decision': _agent_decision()},
    )

    assert clicks.follow_calls == 1
    assert result['follows'] == 1


def test_injected_decision_dry_run_announces_without_any_gesture():
    like_biz = _LikeBusiness(posts_liked=1)
    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(like_biz, clicks)

    result = eng._perform_interactions_on_profile(
        'preview_target',
        _cfg(),
        profile_data={'ai_agent_decision': _agent_decision(dry_run=True)},
    )

    assert like_biz.calls == 0
    assert clicks.follow_calls == 0
    assert result['actually_interacted'] is False
    assert any(message.startswith('Plan simulé @preview_target:') for message in eng.logger.infos)


def test_failed_injected_decision_is_fail_closed_not_legacy_fallback():
    like_biz = _LikeBusiness(posts_liked=1)
    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(like_biz, clicks)

    result = eng._perform_interactions_on_profile(
        'closed_target',
        _cfg(like_probability=1.0, follow_probability=1.0),
        profile_data={'ai_agent_decision': _agent_decision(dry_run=False, ok=False)},
    )

    assert like_biz.calls == 0
    assert clicks.follow_calls == 0
    assert result['actually_interacted'] is False


def test_configured_decision_mode_without_response_is_also_fail_closed():
    like_biz = _LikeBusiness(posts_liked=1)
    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(like_biz, clicks)
    eng._determine_interactions_from_config = lambda _config: (_ for _ in ()).throw(
        AssertionError('missing injected response must not restore probability rolls')
    )

    result = eng._perform_interactions_on_profile(
        'missing_response',
        _cfg(
            like_probability=1.0,
            follow_probability=1.0,
            ai_decision_mode='decide',
            ai_decision_dry_run=False,
        ),
        profile_data={},
    )

    assert like_biz.calls == 0
    assert clicks.follow_calls == 0
    assert result['actually_interacted'] is False
    assert any(message.startswith('Plan final @missing_response:') for message in eng.logger.infos)


def test_a_profile_the_walk_left_gets_no_end_phase(monkeypatch):
    """The walk of the posts left the profile on a post of sexual content (`left_profile`): no story nor
    follow of the end phase on it. What a start phase did stays done."""
    import taktik.core.social_media.instagram.actions.base.base_business.interaction_engine as engine_module

    like_biz = _LikeBusiness(posts_liked=0)
    like_biz._result['left_profile'] = 'adult_content'
    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(like_biz, clicks, story_result={'stories_viewed': 2, 'stories_liked': 0})
    monkeypatch.setattr(engine_module.random, 'random', lambda: 0.99)  # both phases drawn at the end

    res = eng._perform_interactions_on_profile(
        'gina', _cfg(follow_probability=1.0, story_probability=1.0), profile_data=None
    )

    assert res['left_profile'] == 'adult_content'
    assert clicks.follow_calls == 0 and res['stories'] == 0
    assert eng.scroll_actions.to_top_calls == 0, "no return to the header for an end phase"


def test_the_end_phase_runs_when_the_walk_did_not_leave(monkeypatch):
    import taktik.core.social_media.instagram.actions.base.base_business.interaction_engine as engine_module

    clicks = _ClickActions(follow_ok=True)
    eng = _Engine(_LikeBusiness(posts_liked=1), clicks, story_result={'stories_viewed': 2, 'stories_liked': 0})
    monkeypatch.setattr(engine_module.random, 'random', lambda: 0.99)

    res = eng._perform_interactions_on_profile(
        'hugo', _cfg(follow_probability=1.0, story_probability=1.0), profile_data=None
    )

    assert 'left_profile' not in res
    assert clicks.follow_calls == 1 and res['stories'] == 2
