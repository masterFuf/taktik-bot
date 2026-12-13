"""What a spent source is allowed to stop.

A run over several targets splits its budget between them. When target 1 runs out of
followers, the run must move to target 2 — the list ending says something about THAT list,
nothing about the session. Only a session-wide motive (the duration, a global cap, a lost
navigation) may cancel what the remaining targets were allotted.

Reproduced from a real run, 2026-08-21, `emergingartistsswitzerland` + `ernsttheproducer`:
two targets, the first ended on `end_of_list_repeated` after 25 minutes, the second was never
opened, and the session was filed COMPLETED with half its budget unspent.
"""

import pytest

from taktik.core.social_media.instagram.workflows.automation.automation import InstagramAutomation
from taktik.core.social_media.instagram.workflows.common.session import stop_reasons


class _Logger:
    def info(self, *a, **k): pass
    def debug(self, *a, **k): pass
    def warning(self, *a, **k): pass
    def error(self, *a, **k): pass


class _FollowerBusiness:
    """Scripted targets, in the shape the real workflow returns.

    Each target is `(profiles it works before it stops, the motive it stops on)`. Like the real
    loop (`interact_with_followers_direct`), a target that reaches its quota first stops there
    with no motive of its own: its `stop_reason` is empty. A target given as a dict returns that
    result as it is, whatever its quota.
    """

    def __init__(self, outcomes):
        self.outcomes = dict(outcomes)
        self.targets_run = []

    def interact_with_followers_direct(self, target_username, max_interactions, config,
                                       account_id, finalize):
        self.targets_run.append(target_username)
        scripted = self.outcomes.get(target_username, (0, ''))
        if isinstance(scripted, dict):
            return dict(scripted)
        available, stop_reason = scripted
        if available >= max_interactions:
            return {'processed': max_interactions, 'stop_reason': ''}
        return {'processed': available, 'stop_reason': stop_reason}


class _Driver(InstagramAutomation):
    """The real driver method, on an object built only from what it touches."""

    def __init__(self, outcomes):
        self.logger = _Logger()
        self.active_account_id = 1
        self.session_finalized = False
        self.finalised = []
        self.follower_business = _FollowerBusiness(outcomes)
        self.actions = type('_A', (), {'follower_business': self.follower_business})()

    def _finalize_session(self, status='COMPLETED', reason=''):
        self.finalised.append((status, reason))


@pytest.fixture(autouse=True)
def _no_ipc(monkeypatch):
    import taktik.core.social_media.instagram.workflows.automation.automation as automation
    monkeypatch.setattr(automation, "ipc_source_progress", lambda kind, failure_of=None: None)


def test_a_spent_source_hands_over_to_the_next_target():
    driver = _Driver({
        'first': (20, stop_reasons.end_of_list_repeated()),
        'second': (18, ''),
    })

    driver.interact_with_followers(
        target_usernames=['first', 'second'], max_interactions=60,
        config={'distribution': 'balanced'},
    )

    assert driver.follower_business.targets_run == ['first', 'second'], (
        "the first list ending cancelled the budget the second target was allotted"
    )


def test_a_session_motive_still_cancels_the_remaining_targets():
    """The other side: a duration cap means the SESSION is over, targets left or not."""
    driver = _Driver({
        'first': (20, stop_reasons.duration_cap(125)),
        'second': (18, ''),
    })

    driver.interact_with_followers(
        target_usernames=['first', 'second'], max_interactions=60,
        config={'distribution': 'balanced'},
    )

    assert driver.follower_business.targets_run == ['first'], (
        "the run kept spending budget after the session's own limit was reached"
    )
    assert _filed_as(driver) == ('COMPLETED', 'duration_cap')


# -- The motive the run is filed with --------------------------------------------------------
#
# It must say why the RUN stopped. A motive a target gives only says why THAT target stopped:
# a list that ran dry on the way handed its share over to the next targets. Reproduced from a
# real run of 2026-12-12: 56 profiles worked out of 56, filed `end_of_list_suggestions` because
# one of its targets had run dry on the way, and read by the operator as a run that failed.

def _filed_as(driver):
    """The (status, motive code) the run was finalised with, checked to be finalised once."""
    assert len(driver.finalised) == 1, driver.finalised
    status, reason = driver.finalised[0]
    return status, getattr(reason, 'code', reason)


@pytest.mark.parametrize('distribution', ['balanced', 'sequential'])
def test_a_run_that_worked_its_whole_budget_is_completed_though_a_target_ran_dry(distribution):
    driver = _Driver({
        'first': (20, stop_reasons.end_of_list_suggestions()),
        'second': (500, ''),
    })

    result = driver.interact_with_followers(
        target_usernames=['first', 'second'], max_interactions=56,
        config={'distribution': distribution},
    )

    assert result['processed'] == 56
    assert _filed_as(driver) == ('COMPLETED', 'completed'), (
        "a run that worked its whole budget was filed on the motive of a target spent on the way"
    )
    assert driver.finalised[0][1].params == {'interactions': 56}


@pytest.mark.parametrize('distribution', ['balanced', 'sequential'])
def test_a_run_whose_targets_all_ran_dry_ends_on_the_last_ones_motive(distribution):
    driver = _Driver({
        'first': (20, stop_reasons.end_of_list_suggestions()),
        'second': (18, stop_reasons.end_of_list_repeated()),
    })

    result = driver.interact_with_followers(
        target_usernames=['first', 'second'], max_interactions=56,
        config={'distribution': distribution},
    )

    assert result['processed'] == 38
    assert _filed_as(driver) == ('COMPLETED', 'end_of_list_repeated')


def test_a_last_target_run_dry_with_budget_left_ends_on_its_motive():
    """The first target worked its share, the last one ran dry: budget is left, the run says why."""
    driver = _Driver({
        'first': (500, ''),
        'second': (20, stop_reasons.end_of_list_suggestions()),
    })

    result = driver.interact_with_followers(
        target_usernames=['first', 'second'], max_interactions=56,
        config={'distribution': 'balanced'},
    )

    assert result['processed'] == 48
    assert _filed_as(driver) == ('COMPLETED', 'end_of_list_suggestions')


def test_a_session_motive_given_with_the_last_profile_of_the_budget_still_names_the_run():
    """A block seen on the very profile that spent the budget: the operator must read the block."""
    driver = _Driver({
        'first': (500, ''),
        'second': {'processed': 28, 'stop_reason': stop_reasons.action_blocked()},
    })

    result = driver.interact_with_followers(
        target_usernames=['first', 'second'], max_interactions=56,
        config={'distribution': 'balanced'},
    )

    assert result['processed'] == 56
    assert _filed_as(driver) == ('INTERRUPTED', 'action_blocked')


@pytest.mark.parametrize('available, motive, filed', [
    (500, '', 'completed'),
    (12, stop_reasons.end_of_list_suggestions(), 'end_of_list_suggestions'),
])
def test_a_single_target_run_is_filed_as_before(available, motive, filed):
    driver = _Driver({'only': (available, motive)})

    driver.interact_with_followers(
        target_usernames=['only'], max_interactions=30, config={'distribution': 'balanced'},
    )

    assert _filed_as(driver) == ('COMPLETED', filed)
