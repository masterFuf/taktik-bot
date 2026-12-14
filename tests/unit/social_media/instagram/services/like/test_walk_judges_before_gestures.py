"""The walk of a profile's posts judges a post where a comment is planned before any gesture on it.

When the run's AI is on (its comments on or off; off, the comment planned is one of the operator's), a post
where a comment is planned is read and judged by the first lock
(`LikeOrchestration.judge_post_before_comment`, set by the AI hooks) during the glance at it, before its
like. A post of sexual content gets no like and no comment, and the walk leaves the profile; any other
refusal leaves the post without comment, its like kept. A post where no comment is planned asks nothing:
a like alone costs no call. The judgement runs inside the glance, never added to it.

The walk is the production one, its screen readers stubbed.
"""

import taktik.core.shared.behavior.like_method as like_method
import taktik.core.social_media.instagram.services.like.orchestration as module
import taktik.core.social_media.instagram.services.like.post_navigation as post_navigation
from taktik.core.ai.comments.double_lock import (
    REFUSAL_ADULT,
    REFUSAL_OTHER,
    VERDICT_COMMENT,
    VERDICT_DECLINE,
    CommentDecision,
)
from taktik.core.contract.shared import (
    COMMENT_SKIP_POST_ADULT,
    COMMENT_SKIP_POST_DECLINED,
    PROFILE_LEFT_ADULT_CONTENT,
)
from taktik.core.social_media.instagram.services.comment.prepared import PreparedComment
from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration

VERDICT = type("Verdict", (), {"allowed": True, "reason": None})()


class _Log:
    def __getattr__(self, _name):
        return lambda *_args, **_kwargs: None


def _judged(username, verdict, refusal=None):
    decision = CommentDecision(verdict, refusal=refusal, reason="said by the model")
    return PreparedComment(username=username, skip_stage=decision.skip_stage, decision=decision,
                           post_checked=VERDICT)


ADULT = lambda host, username: _judged(username, VERDICT_DECLINE, REFUSAL_ADULT)  # noqa: E731
OTHER = lambda host, username: _judged(username, VERDICT_DECLINE, REFUSAL_OTHER)  # noqa: E731
YES = lambda host, username: _judged(username, VERDICT_COMMENT)  # noqa: E731


class _Walk:
    """The production walk on stubbed screen readers; what it played is kept."""

    def __init__(self, monkeypatch, judge, *, glance_s=0.0, judge_s=0.0):
        host = object.__new__(LikeOrchestration)
        host.default_config = {}
        host.logger = _Log()
        self.host = host
        self.judged = []
        self.played = []
        self.slept = []
        self.returned = False
        self.clock = 0.0
        self.post = 0
        host._open_entry_post_of_profile = lambda *_args, **_kwargs: True
        host._behavior_reading_scale = lambda *_args, **_kwargs: 1.0
        host._is_current_post_reel = lambda: False
        host._current_post_signature = lambda: f"post {self.post}"
        host._extract_likes_count_from_ui = lambda **_kwargs: 12 + self.post
        host._extract_comments_count_from_ui = lambda **_kwargs: 3
        host._is_post_already_liked = lambda: False
        host._action_timestamp = lambda: "now"
        host._notify_gesture = lambda *_args, **_kwargs: None
        host._human_like_delay = lambda *_args, **_kwargs: None
        host._return_to_profile_from_post = self._return

        def advance(*_args, **_kwargs):
            self.post += 1
            return True

        host._advance_or_exit_reel = advance
        if judge is not None:
            def timed_judge(walk_host, username):
                self.judged.append(self.post)
                self.clock += judge_s
                return judge(walk_host, username)

            host.judge_post_before_comment = timed_judge

        def engagement(sequence, _username, _custom, _config, post_checked=None, prepared_comment=None):
            self.played.append((self.post, tuple(sequence), prepared_comment))
            return "like" in sequence, "comment" in sequence

        host._run_engagement_sequence = engagement
        monkeypatch.setattr(module.time, "sleep", self._sleep)
        monkeypatch.setattr(module.time, "monotonic", lambda: self.clock)
        monkeypatch.setattr(post_navigation.time, "sleep", self._sleep)
        monkeypatch.setattr(like_method.random, "random", lambda: 0.0)
        monkeypatch.setattr(post_navigation, "content_dwell", lambda _prose: glance_s)
        monkeypatch.setattr(module, "check_post_terms", lambda *_args, **_kwargs: VERDICT)
        monkeypatch.setattr(module, "plan_engagement_sequence",
                            lambda like, comment: (("like",) if like else ()) + (("comment",) if comment else ()))

    def _sleep(self, seconds):
        self.slept.append(seconds)
        self.clock += seconds

    def _return(self):
        self.returned = True

    def run(self, *, max_likes=2, should_comment=True, max_comments=1):
        return self.host.like_posts_with_sequential_scroll(
            "target", max_likes=max_likes, profile_data={"posts_count": 30},
            should_comment=should_comment, max_comments=max_comments)


def test_a_post_of_sexual_content_gets_no_gesture_and_the_walk_leaves_the_profile(monkeypatch):
    walk = _Walk(monkeypatch, ADULT)

    stats = walk.run()

    assert walk.played == [], "no like, no comment on the post"
    assert walk.judged == [0]
    assert stats["left_profile"] == PROFILE_LEFT_ADULT_CONTENT
    assert stats["posts_liked"] == 0
    assert walk.post == 0, "no next post of this profile"
    assert walk.returned is True, "back on the profile"


def test_another_refusal_keeps_the_like_and_leaves_the_post_without_comment(monkeypatch):
    walk = _Walk(monkeypatch, OTHER)

    stats = walk.run(max_likes=1)

    assert walk.played[0][:2] == (0, ("like",)), "the like stays, no comment step"
    assert stats["posts_liked"] == 1
    assert stats["left_profile"] is None
    assert walk.judged[0] == 0


def test_a_post_the_first_lock_lets_through_carries_its_judgement_to_the_comment(monkeypatch):
    walk = _Walk(monkeypatch, YES)

    stats = walk.run(max_likes=1)

    post, sequence, prepared = walk.played[0]
    assert (post, sequence) == (0, ("like", "comment"))
    assert prepared is not None and prepared.skip_stage is None
    assert stats["posts_commented"] == 1
    assert walk.judged == [0], "judged once, before the like"


def test_no_comment_planned_no_judgement(monkeypatch):
    walk = _Walk(monkeypatch, ADULT)

    stats = walk.run(max_likes=2, should_comment=False)

    assert walk.judged == [], "a like alone asks nothing"
    assert stats["posts_liked"] == 2
    assert stats["left_profile"] is None


def test_the_comments_done_no_more_judgement(monkeypatch):
    walk = _Walk(monkeypatch, YES)

    stats = walk.run(max_likes=3, max_comments=1)

    assert walk.judged == [0], "the post after the comment is liked without a call"
    assert stats["posts_liked"] == 3
    assert [sequence for _post, sequence, _prepared in walk.played][1:] == [("like",), ("like",)]


def test_three_judgements_at_most_on_a_profile(monkeypatch):
    walk = _Walk(monkeypatch, OTHER)

    walk.run(max_likes=5, max_comments=1)

    assert walk.judged == [0, 1, 2], "three comment attempts on a profile, paid or not"


def test_without_the_ai_the_walk_glances_and_engages_as_before(monkeypatch):
    walk = _Walk(monkeypatch, None, glance_s=0.4)

    stats = walk.run(max_likes=1)

    assert walk.played[0][2] is None, "no judgement handed to the comment"
    assert walk.played[0][1] == ("like", "comment")
    assert 0.4 in walk.slept
    assert stats["posts_commented"] == 1


def test_the_judgement_runs_inside_the_glance(monkeypatch):
    walk = _Walk(monkeypatch, YES, glance_s=2.0, judge_s=0.5)

    walk.run(max_likes=1)

    assert 1.5 in walk.slept, "only what is left of the glance is waited after the judgement"
    assert 2.0 not in walk.slept


def test_a_judgement_longer_than_the_glance_adds_no_wait(monkeypatch):
    walk = _Walk(monkeypatch, YES, glance_s=1.0, judge_s=2.5)

    walk.run(max_likes=1)

    assert all(seconds in (0.3,) for seconds in walk.slept), walk.slept


def test_the_profile_s_skip_stage_names_are_the_contract_s():
    assert ADULT(None, "x").skip_stage == COMMENT_SKIP_POST_ADULT
    assert OTHER(None, "x").skip_stage == COMMENT_SKIP_POST_DECLINED


def test_an_unmeasured_ai_leaves_the_walk_its_custom_comment_without_a_call(monkeypatch):
    """The AI on, its comments off, comment models nobody measured at the provider: no judge is exposed, and
    the walk plays its planned comment (a custom one) as without the AI, asking no model."""
    import taktik.core.social_media.instagram.workflows.common.ai_hooks as ai_hooks
    from unit.ai_comment_models import two_locks

    ai, models = two_locks(provider="anthropic")
    ai_hooks.install_instagram_ai_hooks(ai=ai, ai_config={"smartComments": False}, device=object(),
                                        language="fr", log=lambda *_a: None)
    walk = _Walk(monkeypatch, None)

    stats = walk.run(max_likes=1)

    assert walk.played[0] == (0, ("like", "comment"), None), walk.played
    assert stats["posts_commented"] == 1
    assert models.calls == []
