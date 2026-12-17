"""Accounts followed per follower: a floor that refuses the profile, and one that keeps the follow."""

import pytest

from taktik.core.shared.filtering import apply_comprehensive_filter
from taktik.core.shared.filtering.profile_filters import deserves_a_follow, follows_per_follower


def _profile(followers, following):
    return {'username': 'someone', 'followers_count': followers, 'following_count': following, 'posts_count': 30}


@pytest.mark.parametrize('followers, following, ratio', [(500, 400, 0.8), (0, 40, 40.0), (None, 40, None), (40, None, None)])
def test_the_ratio_is_the_accounts_followed_per_follower(followers, following, ratio):
    assert follows_per_follower(_profile(followers, following)) == ratio


def test_a_profile_under_the_floor_is_refused_with_its_ratio():
    verdict = apply_comprehensive_filter(_profile(1000, 790), {'min_follows_per_follower': 0.8})

    assert verdict['suitable'] is False
    assert verdict['category'] == 'low_follows_per_follower'
    assert verdict['reasons'] == ['Follows too few accounts for its followers (0.79 < 0.8)']


def test_a_profile_on_the_floor_passes():
    assert apply_comprehensive_filter(_profile(1000, 800), {'min_follows_per_follower': 0.8})['suitable'] is True


@pytest.mark.parametrize('criteria', [{}, {'min_follows_per_follower': 0}, {'min_follows_per_follower': None}])
def test_no_floor_refuses_nobody(criteria):
    assert apply_comprehensive_filter(_profile(5000, 10), criteria)['suitable'] is True


@pytest.mark.parametrize('followers, following, code', [
    (None, 300, 'followers_count_unreadable'), (300, None, 'following_count_unreadable')])
def test_a_counter_not_read_is_said_and_not_taken_for_a_low_ratio(followers, following, code):
    verdict = apply_comprehensive_filter(_profile(followers, following), {'min_follows_per_follower': 0.8})

    assert (verdict['suitable'], verdict['reasons']) == (False, [code])


@pytest.mark.parametrize('followers, following, floor, followed', [
    (1000, 1200, 1.2, True), (1000, 1190, 1.2, False), (1000, 10, 0, True), (1000, 10, None, True),
    (None, 1200, 1.2, False), (1000, None, 1.2, False)])
def test_the_follow_floor(followers, following, floor, followed):
    assert deserves_a_follow(_profile(followers, following), {'follow_min_follows_per_follower': floor}) is followed
