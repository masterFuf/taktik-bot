"""The home feed likes and comments only a post the first lock judged and kept.

Before, the Feed liked a post on a draw and commented it on a second draw: no model had seen the post. Now
every gesture planned on a post waits for the first lock's judgement (`post_needs_decision(in_feed=True)`,
the judge the AI comment hook installs): kept, the post is liked (the like bound to the post judged) and
commented when planned, on that same judgement; refused or not judged, it gets no gesture, no reading
and no excursion, and the Feed goes on to the next post. Ads and suggested posts are skipped before any
judgement. The walk of a profile's posts is not touched: a like alone asks nothing there.

The phone is played by doubles; the judge is a double of the installed one (it never raises, and says
its refusals itself). Texts and handles are invented.
"""

import types

import pytest

import taktik.core.social_media.instagram.workflows.automation.feed.workflow as feed_module
from taktik.core.contract.shared import (
    COMMENT_SKIP_DECISION_FAILED,
    COMMENT_SKIP_POST_ADULT,
    COMMENT_SKIP_POST_DECLINED,
)
from taktik.core.shared.diagnostics import run_halt
from taktik.core.social_media.instagram.services.comment.prepared import PreparedComment
from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration
from taktik.core.social_media.instagram.workflows.automation.feed.workflow import FeedBusiness
from taktik.core.social_media.instagram.workflows.automation.workflow_defaults import FEED_DEFAULTS

_QUIET = types.SimpleNamespace(**{level: (lambda *a, **k: None)
                                   for level in ("debug", "info", "success", "warning", "error")})


class _Stats:
    def __init__(self):
        self.counts = {}

    def increment(self, name, value=1):
        self.counts[name] = self.counts.get(name, 0) + value


def _feed(authors, sponsored=()):
    """A Feed on a phone of doubles: `authors` are the posts met in order, `sponsored` the indexes of
    the ones that are ads. Every gesture asked is written down in `feed.gestures`."""
    feed = object.__new__(FeedBusiness)
    feed.logger = _QUIET
    feed.default_config = {**FEED_DEFAULTS}
    feed.session_manager = None
    feed.automation = None
    feed.stats_manager = _Stats()
    feed.gestures = []
    position = {"index": 0}
    feed.nav_actions = types.SimpleNamespace(navigate_to_home=lambda: True)

    def advance(**_kwargs):
        position["index"] += 1
        return {"on_feed": True}

    feed.scroll_actions = types.SimpleNamespace(
        human_reading_pause=lambda **k: feed.gestures.append(("read", authors[position["index"]])),
        scroll_feed_to_next_post=advance,
    )
    feed._is_sponsored_post = lambda: position["index"] in sponsored
    feed._is_reel_post = lambda: False
    feed._get_current_post_author = lambda: authors[position["index"]]
    feed.has_feed_suggestions_carousel = lambda: False
    feed._stop_if_action_blocked = lambda username, action: False
    feed._engage_post_author = lambda username, config, stats: feed.gestures.append(("visit", username))

    def like(record_as=None, post_checked=None):
        feed.gestures.append(("like", record_as, post_checked))
        return True

    def comment(author, config, comment_text=None, prepared_comment=None):
        feed.gestures.append(("comment", author, prepared_comment))
        return {"commented": True}

    feed._like_current_post = like
    feed._comment_feed_post = comment
    return feed


def _judge(verdicts):
    """A judge saying, per author, None (kept) or the stage of its refusal. Returns the authors judged."""
    judged = []

    def judge(_host, username):
        judged.append(username)
        stage = verdicts.get(username)
        return PreparedComment(username=username, author=username, identity=f"{username} a publié une photo",
                               skip_stage=stage, skip_reason=f"refused: {stage}" if stage else "")

    LikeOrchestration.judge_post_before_comment = staticmethod(judge)
    return judged


def _run(**overrides):
    return {
        "max_interactions": 3, "max_posts_to_check": 3,
        "like_percentage": 100, "comment_percentage": 0,
        "view_feed_stories": False, "follow_suggestions": False,
        "min_post_likes": 0, "max_post_likes": 0, "capture_ads": False,
        "interact_with_post_author": False, "interact_with_post_likers": False,
        **overrides,
    }


@pytest.fixture
def cards(monkeypatch):
    run_halt.reinitialiser()
    said = []
    monkeypatch.setattr(feed_module.time, "sleep", lambda *a, **k: None)
    monkeypatch.setattr(feed_module.IPCEmitter, "emit_feed_decision",
                        lambda author, action, reason=None: said.append((author, action, reason)))
    yield said
    run_halt.reinitialiser()


def _kinds(feed):
    return [gesture[0] for gesture in feed.gestures]


def test_a_post_the_ai_kept_is_liked_and_the_like_bound_to_the_post_judged(cards):
    feed = _feed(["ann", "ann", "ann"])
    judged = _judge({})

    stats = feed.interact_with_feed(_run(max_interactions=1, max_posts_to_check=1))

    assert judged == ["ann"]
    likes = [g for g in feed.gestures if g[0] == "like"]
    assert len(likes) == 1
    assert likes[0][2].identity == "ann a publié une photo", "the like is not bound to the post judged"
    assert stats["likes_made"] == 1
    assert (stats["posts_judged"], stats["posts_kept"], stats.get("posts_refused", 0)) == (1, 1, 0)
    assert feed.stats_manager.counts["posts_kept"] == 1


def test_a_post_kept_with_a_comment_planned_is_liked_then_commented_on_the_same_judgement(cards):
    feed = _feed(["ann", "ann", "ann"])
    _judge({})

    stats = feed.interact_with_feed(_run(comment_percentage=100, max_interactions=1, max_posts_to_check=1))

    assert _kinds(feed) == ["like", "comment", "read"]
    judgement = feed.gestures[1][2]
    assert judgement is not None and judgement.skip_stage is None, "the comment did not get the judgement"
    assert feed.gestures[0][2].identity == judgement.identity
    assert stats["comments_made"] == 1
    assert cards == [("ann", "like_comment", "Commenté")]


def test_a_post_the_ai_refused_gets_no_gesture_and_the_feed_goes_on(cards):
    feed = _feed(["bob", "cat", "dan"])
    judged = _judge({"bob": COMMENT_SKIP_POST_ADULT, "cat": COMMENT_SKIP_POST_DECLINED})

    stats = feed.interact_with_feed(_run(comment_percentage=100, interact_with_post_author=True))

    assert judged == ["bob", "cat", "dan"]
    # Only dan's post is touched: liked, commented, read, its author visited.
    assert [g[0:2] for g in feed.gestures] == [("like", "dan"), ("comment", "dan"), ("read", "dan"), ("visit", "dan")]
    assert stats["likes_made"] == 1 and stats["comments_made"] == 1
    assert (stats["posts_judged"], stats["posts_kept"], stats["posts_refused"]) == (3, 1, 2)
    assert stats["refusals"] == {COMMENT_SKIP_POST_ADULT: 1, COMMENT_SKIP_POST_DECLINED: 1}
    assert cards[:2] == [("bob", "skip", "Refusé par l'IA"), ("cat", "skip", "Refusé par l'IA")]


def test_a_judgement_that_failed_is_no_gesture(cards):
    feed = _feed(["eve", "eve"])
    _judge({"eve": COMMENT_SKIP_DECISION_FAILED})

    stats = feed.interact_with_feed(_run(max_interactions=2, max_posts_to_check=2, comment_percentage=100))

    assert feed.gestures == []
    assert stats["likes_made"] == 0 and stats["refusals"] == {COMMENT_SKIP_DECISION_FAILED: 2}


def test_without_a_judge_on_the_run_the_feed_gives_no_gesture(cards):
    feed = _feed(["fay", "fay"])
    LikeOrchestration.judge_post_before_comment = None

    stats = feed.interact_with_feed(_run(max_interactions=2, max_posts_to_check=2))

    assert feed.gestures == []
    assert stats["likes_made"] == 0
    assert stats["posts_unjudged"] == 2 and stats.get("posts_judged", 0) == 0
    assert cards == [("fay", "skip", "Sans juge IA")] * 2


def test_an_ad_is_skipped_before_any_judgement(cards):
    feed = _feed(["ad_seller", "gus", "gus"], sponsored=(0,))
    judged = _judge({})

    stats = feed.interact_with_feed(_run(max_interactions=2, max_posts_to_check=2))

    assert judged == ["gus"], "an ad was shown to the model"
    assert stats["posts_skipped_ads"] == 1


def test_the_crawl_skips_ads_and_suggestions_without_a_judgement(cards):
    """The advance to the next real post skips ads and suggested posts (`scroll_feed_to_next_post`): the
    judge only sees the posts the loop stops on."""
    feed = _feed(["hal", "ivy", "ivy"])
    judged = _judge({})
    asked = []

    def advance(**kwargs):
        asked.append((kwargs["skip_ads"], kwargs["skip_suggested"]))
        feed._get_current_post_author = lambda: "ivy"
        return {"on_feed": True, "ads_skipped": 1, "suggested_skipped": 2}

    feed.scroll_actions.scroll_feed_to_next_post = advance

    stats = feed.interact_with_feed(_run(max_interactions=2, max_posts_to_check=2))

    assert judged == ["hal", "ivy"]
    assert asked[0] == (True, True)
    assert stats["posts_skipped_ads"] == 2 and stats["posts_skipped_suggested"] == 4


def test_a_post_with_no_gesture_planned_is_not_judged(cards):
    """No like drawn (and so no comment): nothing to decide, no paid call."""
    feed = _feed(["jo", "jo"])
    judged = _judge({})

    stats = feed.interact_with_feed(_run(like_percentage=0, comment_percentage=100,
                                         max_interactions=2, max_posts_to_check=2))

    assert judged == []
    assert stats.get("posts_judged", 0) == 0
    assert _kinds(feed) == ["read", "read"]


def test_the_judgements_of_a_pass_never_exceed_its_posts_budget(cards):
    """A pass judges at most one post per post browsed: its posts budget caps its paid calls, and the pass
    ends on it and says so (`posts_cap`), whatever the first lock answered."""
    feed = _feed(["kim"] * 9)
    judged = _judge({"kim": COMMENT_SKIP_POST_DECLINED})

    stats = feed.interact_with_feed(_run(max_interactions=8, max_posts_to_check=8))

    assert len(judged) == 8
    assert stats["posts_checked"] == 8 and stats["posts_refused"] == 8
    assert stats["stop_reason"].code == "posts_cap"


# --- The AI on, its comments off: the account that must never get an AI comment ---
# The judge comes with the run's AI (`install_instagram_ai_hooks`), its comments on or off; only the AI
# writing of a comment waits for `smartComments`. The judge's reading of the screen is played by a double
# (the module function the installed judge calls); the comment action is the production one, unhooked.


def _ai_on_comments_off(monkeypatch):
    """The hooks installed for a run whose AI is on and its comments off. Returns the AI's model calls."""
    import taktik.core.social_media.instagram.workflows.common.ai_hooks as ai_hooks
    from unit.ai_comment_models import two_locks

    ai, models = two_locks()
    monkeypatch.setattr(ai_hooks, "judge_post_for_comment",
                        lambda host, username, **_kwargs: PreparedComment(
                            username=username, author=username, identity=f"{username} a publié une photo"))

    class Device:
        def screenshot(self):
            raise AssertionError("no screenshot outside the judge")

    ai_hooks.install_instagram_ai_hooks(ai=ai, ai_config={"smartComments": False}, device=Device(),
                                        language="fr", log=lambda *_a: None)
    return models


def _unhooked_comment_action(feed):
    """The feed's comment step on the production comment action; what it answered is kept."""
    from loguru import logger

    from taktik.core.social_media.instagram.services.comment.action import CommentAction

    action = object.__new__(CommentAction)
    action.logger = logger.bind(module="test_feed_engages_only_posts_the_ai_kept")
    action.default_config = {}
    feed.comment_business = action
    answers = []
    del feed._comment_feed_post
    step = feed._comment_feed_post
    feed._comment_feed_post = lambda *args, **kwargs: answers.append(step(*args, **kwargs)) or answers[-1]
    return answers


def test_ai_on_comments_off_likes_the_posts_kept_and_writes_no_comment_by_ai(cards, monkeypatch):
    models = _ai_on_comments_off(monkeypatch)
    feed = _feed(["lea", "lea", "lea"])
    answers = _unhooked_comment_action(feed)

    stats = feed.interact_with_feed(_run(comment_percentage=100, max_interactions=2, max_posts_to_check=2))

    assert stats["likes_made"] == 2 and stats["posts_kept"] == 2
    assert stats["comments_made"] == 0
    assert [answer.get("skip_reason") for answer in answers] == ["no_comment_text"] * 2, \
        "the comment step did not reach the unhooked action"
    assert models.calls == [], "a model was asked to write"


def test_ai_on_comments_off_and_a_comment_share_at_0_gives_no_comment_at_all(cards, monkeypatch):
    _ai_on_comments_off(monkeypatch)
    feed = _feed(["max", "max", "max"])

    stats = feed.interact_with_feed(_run(comment_percentage=0, custom_comments=["Très belle photo"],
                                         max_interactions=2, max_posts_to_check=2))

    assert stats["likes_made"] == 2
    assert [gesture for gesture in feed.gestures if gesture[0] == "comment"] == []
    assert stats["comments_made"] == 0


def test_an_unmeasured_judge_is_not_exposed_to_the_feed(cards, monkeypatch):
    """Comment models nobody measured: the launch refuses the Feed (`FEED_NEEDS_AI`); a Feed reached anyway
    finds no judge, gives no gesture and asks no model."""
    import taktik.core.social_media.instagram.workflows.common.ai_hooks as ai_hooks
    from unit.ai_comment_models import two_locks

    ai, models = two_locks(provider="anthropic")
    ai_hooks.install_instagram_ai_hooks(ai=ai, ai_config={"smartComments": True}, device=object(),
                                        language="fr", log=lambda *_a: None)
    feed = _feed(["ned", "ned", "ned"])

    assert feed._judge_feed_post("ned") is None
    stats = feed.interact_with_feed(_run(comment_percentage=100, max_interactions=2, max_posts_to_check=2))

    assert feed.gestures == [] and models.calls == []
    assert stats["posts_unjudged"] == 2 and stats.get("posts_judged", 0) == 0
