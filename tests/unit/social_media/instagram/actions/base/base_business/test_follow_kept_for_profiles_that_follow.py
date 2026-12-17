"""`followMinFollowsPerFollower` takes the follow away and leaves the likes of the plan.

From the app's payload to the gesture: the config is the one the launcher builds, the engine is the
real one, only the phone is stubbed (`test_interaction_engine_min_likes`).
"""

import pytest

from taktik.core.social_media.instagram.workflows.automation.config import FilterCriteria
from taktik.core.social_media.instagram.workflows.automation.config_builder import build_instagram_automation_config
from taktik.core.social_media.instagram.workflows.common.interaction_config import build_interaction_config

from test_interaction_engine_min_likes import _ClickActions, _Engine, _LikeBusiness


def _visit(following, filters):
    built = build_instagram_automation_config({
        'workflowType': 'target_followers', 'target': 'someone', 'limits': {'maxProfiles': 5},
        'filters': filters})
    config = build_interaction_config({
        'like_probability': 1.0, 'follow_probability': 1.0, 'comment_probability': 0.0,
        'story_probability': 0.0, 'filters': FilterCriteria.from_action(built['actions'][0]).to_dict()})
    clicks, likes = _ClickActions(follow_ok=True), _LikeBusiness()
    _Engine(likes, clicks)._perform_interactions_on_profile('someone', config, profile_data={
        'posts_count': 30, 'follow_button_state': 'follow', 'followers_count': 1000, 'following_count': following})
    return clicks.follow_calls, likes.calls


@pytest.mark.parametrize('following, filters, follows', [
    (900, {'followMinFollowsPerFollower': 1.2}, 0),
    (1300, {'followMinFollowsPerFollower': 1.2}, 1),
    (900, {}, 1),
])
def test_the_follow_goes_to_profiles_over_the_floor_and_the_likes_to_all(following, filters, follows):
    assert _visit(following, filters) == (follows, 1)


def test_the_refusal_floor_reaches_the_filter_criteria():
    built = build_instagram_automation_config({
        'workflowType': 'target_followers', 'target': 'someone', 'filters': {'minFollowsPerFollower': 0.8}})

    assert FilterCriteria.from_action(built['actions'][0]).to_dict()['min_follows_per_follower'] == 0.8
