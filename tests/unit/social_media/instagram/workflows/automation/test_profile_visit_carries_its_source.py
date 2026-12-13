"""Every profile a sourced run opens says which source it came from.

A run over several targets (up to ten since the app's multi-target page) used to be known by its
first target alone (`sessions_unified.target`): every contact it made was put on that target, and
"which target brings followers back" came out wrong for the nine others. The profile pipeline knows
the source of each profile it opens (`_process_profile_on_screen(source_type, source_name)`): the
`instagram_profile_visit` line now carries it, in the words of `source_progress` (a handle without
its `@`, a hashtag without its `#`, the post link), and the app keeps one line per contact.
"""

import pytest

from taktik.core.social_media.instagram.actions.base.base_business import profile_processing
from taktik.core.social_media.instagram.actions.base.base_business.profile_processing import (
    ProfileProcessingMixin,
    contact_source,
)
from taktik.core.social_media.instagram.workflows.automation.automation import InstagramAutomation


class _Logger:
    def debug(self, *a, **k): pass
    def info(self, *a, **k): pass
    def success(self, *a, **k): pass
    def warning(self, *a, **k): pass
    def error(self, *a, **k): pass


class _ProfileBusiness:
    def get_complete_profile_info(self, username=None, navigate_if_needed=False, **kwargs):
        return {'username': username, 'is_private': False, 'followers_count': 100}


class _FilteringBusiness:
    def apply_comprehensive_filter(self, profile_data, filter_criteria):
        return {'suitable': True, 'reasons': []}


class _StatsManager:
    def increment(self, *a, **k): pass


class _Pipeline(ProfileProcessingMixin):
    """The real pipeline, its readers of the screen faked out."""

    def __init__(self):
        self.logger = _Logger()
        self.profile_business = _ProfileBusiness()
        self.filtering_business = _FilteringBusiness()
        self.stats_manager = _StatsManager()

    def _perform_interactions_on_profile(self, username, config, profile_data=None):
        return {'actually_interacted': True}

    def _record_filtered_in_db(self, *a, **k):
        pass


@pytest.fixture
def visits(monkeypatch):
    """The `instagram_profile_visit` lines the pipeline asks for: (handle, source)."""
    calls = []
    monkeypatch.setattr(
        profile_processing.InstagramWorkflowStateService,
        'mark_profile_as_processed',
        staticmethod(lambda *a, **k: True),
    )
    monkeypatch.setattr(profile_processing, 'emit_step', lambda *a, **k: None)
    monkeypatch.setattr(
        profile_processing.IPCEmitter,
        'emit_profile_visit',
        staticmethod(lambda username, source=None: calls.append((username, source))),
    )
    return calls


@pytest.mark.parametrize('source_type, source_name, expected', [
    ('FOLLOWER', 'shop_one', {'kind': 'target', 'value': 'shop_one'}),
    ('HASHTAG', '#travel', {'kind': 'hashtag', 'value': 'travel'}),
    ('POST_URL', 'https://www.instagram.com/p/AbC123/', {'kind': 'post_url', 'value': 'https://www.instagram.com/p/AbC123/'}),
])
def test_a_sourced_profile_carries_its_source(visits, source_type, source_name, expected):
    _Pipeline()._process_profile_on_screen('a_fan', {}, source_type=source_type, source_name=source_name)

    assert visits == [('a_fan', expected)]


@pytest.mark.parametrize('source_type, source_name', [
    ('SELECTION', 'target_search'),
    ('SUGGESTIONS', 'discover_people'),
    ('NOTIFICATIONS', 'notifications_suggestions'),
    ('UNKNOWN', ''),
])
def test_a_profile_with_no_source_of_its_own_carries_none(visits, source_type, source_name):
    _Pipeline()._process_profile_on_screen('a_fan', {}, source_type=source_type, source_name=source_name)

    assert visits == [('a_fan', None)]


def test_a_source_without_a_name_is_none():
    assert contact_source('FOLLOWER', '') is None
    assert contact_source('HASHTAG', '#') is None


class _FollowerBusiness:
    """Each target's list, worked by the real pipeline with the call of the direct workflow.

    `followers/workflows/direct/profile_processing.py` hands every profile of a target's list to
    `_process_profile_on_screen(source_type='FOLLOWER', source_name=<the target>)`.
    """

    def __init__(self, fans_by_target):
        self.fans_by_target = fans_by_target
        self.pipeline = _Pipeline()

    def interact_with_followers_direct(self, target_username, max_interactions, config, account_id, finalize):
        fans = self.fans_by_target[target_username][:max_interactions]
        for fan in fans:
            self.pipeline._process_profile_on_screen(
                fan, {}, source_type='FOLLOWER', source_name=target_username,
                account_id=account_id, session_id=7,
            )
        return {'processed': len(fans), 'stop_reason': ''}


class _Driver(InstagramAutomation):
    """The real multi-target driver, on an object built only from what it touches."""

    def __init__(self, fans_by_target):
        self.logger = _Logger()
        self.active_account_id = 1
        self.session_finalized = False
        self.follower_business = _FollowerBusiness(fans_by_target)
        self.actions = type('_A', (), {'follower_business': self.follower_business})()

    def _finalize_session(self, status='COMPLETED', reason=''):
        pass


def test_a_run_over_several_targets_puts_each_contact_on_its_own_target(visits, monkeypatch):
    import taktik.core.social_media.instagram.workflows.automation.automation as automation
    monkeypatch.setattr(automation, 'ipc_source_progress', lambda kind, failure_of=None: None)
    driver = _Driver({
        'shop_one': ['fan_a', 'fan_b'],
        'shop_two': ['fan_c', 'fan_d'],
        'shop_three': ['fan_e'],
    })

    driver.interact_with_followers(
        target_usernames=['shop_one', 'shop_two', 'shop_three'], max_interactions=5,
        config={'distribution': 'sequential'},
    )

    assert visits == [
        ('fan_a', {'kind': 'target', 'value': 'shop_one'}),
        ('fan_b', {'kind': 'target', 'value': 'shop_one'}),
        ('fan_c', {'kind': 'target', 'value': 'shop_two'}),
        ('fan_d', {'kind': 'target', 'value': 'shop_two'}),
        ('fan_e', {'kind': 'target', 'value': 'shop_three'}),
    ]
