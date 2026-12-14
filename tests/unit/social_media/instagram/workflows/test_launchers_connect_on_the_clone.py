"""Each Instagram launcher reads the clone it runs on, and hands it to the host's connection.

The DM inbox, the notifications, the Taktik Agent, the cold DM and the story relay took a device
their host had already connected: the bridge read `packageName` itself, and a CLI run got the
clone only when its handler thought of reading it (the story relay never did). The launcher now
reads the package with the rest of the payload (`package_name_from_payload`, the account flows'
reading) and asks the injected `connect` for the phone on that package, after its refusals.

The automation read `packageName` on its own (no `package_name`, no trimming), its CLI handler adding
the alias for it; it reads through the same helper since decision D3 of 2026-09-27, and asks its host
for the phone through `connect` too since 2026-10-18 (it was handed a phone its host had connected).
The scraping asked the same way but read `packageName` by hand (`payload.get("packageName") or None`:
no `package_name`, no trimming), a second reading of the same field; it reads through the same helper
since 2026-10-26, so one payload names one package for every launcher. The publication read it with its
request but asked its host for a bare device; it asks for the phone on that package since 2026-11-21.

The hosts read it a second time: the automation bridge built its app on its own `packageName` and
ignored the package its `connect` was handed, the persona bridge read it by hand. The structural test
of `tests/unit/kernel/test_handler_params.py` names any reading of the field outside its one reader,
on every platform.
"""

from __future__ import annotations

import pytest

CLONE = "com.instagram.clone"


class Connected(Exception):
    """The launcher asked for the phone: what it asked with is what the test reads."""


def _connect(seen):
    def connect(package_name, *rest):
        seen.append(package_name)
        raise Connected()

    return connect


def _dm(payload, connect):
    from taktik.core.social_media.instagram.workflows.dm.agent_handler import run_instagram_dm

    return run_instagram_dm(payload, connect=connect)


def _notifications(payload, connect):
    from taktik.core.social_media.instagram.workflows.notifications.agent_handler import (
        run_instagram_notifications,
    )

    return run_instagram_notifications(payload, connect=connect)


def _agent(payload, connect):
    from taktik.core.social_media.instagram.workflows.agent.agent_handler import run_instagram_agent

    return run_instagram_agent({"openrouter_api_key": "sk-test", **payload}, connect=connect)


def _cold_dm(payload, connect):
    from taktik.core.social_media.instagram.workflows.cold_dm.agent_handler import run_instagram_cold_dm

    return run_instagram_cold_dm({"recipients": ["ana"], "messages": ["hi"], **payload}, connect=connect)


def _story_relay(payload, connect):
    from taktik.core.social_media.instagram.workflows.tasks.agent_handler import run_instagram_story_relay

    return run_instagram_story_relay({"source_username": "source", **payload}, device_id="SERIAL", connect=connect)


def _automation(payload, connect):
    from taktik.core.social_media.instagram.workflows.automation.agent_handler import run_instagram_automation

    # A feed that likes nothing: one that likes needs the AI's judge (`FEED_NEEDS_AI`), refused before the phone.
    return run_instagram_automation({"workflowType": "feed", "probabilities": {"like": 0}, **payload}, connect=connect)


def _scraping(payload, connect):
    from taktik.core.social_media.instagram.workflows.scraping.agent_handler import run_instagram_scraping

    return run_instagram_scraping({"type": "usernames", "usernames": ["ana"], **payload}, connect=connect)


def _publish(payload, connect):
    from taktik.core.social_media.instagram.workflows.publish.agent_handler import run_instagram_publish

    return run_instagram_publish({"mediaPaths": [__file__], **payload}, device_id="SERIAL", connect=connect)


LAUNCHERS = {
    "automation": (_automation, {}),
    "dm_read": (_dm, {"command": "read"}),
    "dm_send": (_dm, {"command": "send", "username": "ana", "message": "hi"}),
    "notifications": (_notifications, {"command": "scan"}),
    "taktik_agent": (_agent, {}),
    "cold_dm": (_cold_dm, {}),
    "story_relay": (_story_relay, {}),
    "scraping": (_scraping, {}),
    "publish": (_publish, {}),
}


@pytest.mark.parametrize("name", LAUNCHERS)
def test_the_clone_of_the_payload_is_the_one_connected(name):
    launch, payload = LAUNCHERS[name]
    seen = []

    with pytest.raises(Connected):
        launch({**payload, "packageName": CLONE}, _connect(seen))

    assert seen == [CLONE]


@pytest.mark.parametrize("name", LAUNCHERS)
def test_the_clone_under_its_cli_name_is_the_one_connected(name):
    launch, payload = LAUNCHERS[name]
    seen = []

    with pytest.raises(Connected):
        launch({**payload, "package_name": f" {CLONE} "}, _connect(seen))

    assert seen == [CLONE]


@pytest.mark.parametrize("name", LAUNCHERS)
def test_without_a_clone_the_installed_instagram_is_connected(name):
    launch, payload = LAUNCHERS[name]
    seen = []

    with pytest.raises(Connected):
        launch(payload, _connect(seen))

    assert seen == [None]


REFUSED = {
    "automation": (_automation, {"limits": {"maxProfiles": 501}}),
    "scraping": (_scraping, {"usernames": []}),
    "dm_send": (_dm, {"command": "send", "username": "ana"}),
    "notifications": (_notifications, {"command": "reply"}),
    "cold_dm": (_cold_dm, {"recipients": []}),
    "story_relay": (_story_relay, {"source_username": ""}),
    "publish": (_publish, {"mediaPaths": []}),
}


@pytest.mark.parametrize("name", REFUSED)
def test_a_refused_run_never_connects(name):
    launch, payload = REFUSED[name]
    seen = []

    with pytest.raises(ValueError):
        launch({**payload, "packageName": CLONE}, _connect(seen))

    assert seen == []
