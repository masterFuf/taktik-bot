"""Who liked or commented a post is told for every row read, known to the base or not.

The scraping leaves the people it knows aside before it says a word of them: someone who reacts under
two posts was seen once. And a commenter's text was read by nothing in the collection.

The lists are real captures: the likers sheet of a post (Instagram 410 in English), the comment
sheets of 410 (texts in the Litho dump, taken with the screen) and of 447 (texts on the screen).
"""

import dataclasses
import time
from types import SimpleNamespace

import pytest
from loguru import logger

import taktik.core.social_media.instagram.workflows.scraping.list_scraping as list_scraping
from taktik.core.clone.device.proxy import CloneAwareDeviceProxy
from taktik.core.shared.device.facade import BaseDeviceFacade
from taktik.core.social_media.instagram.actions.atomic.detection import DetectionActions
from taktik.core.social_media.instagram.actions.atomic.scroll import ScrollActions
from taktik.core.social_media.instagram.actions.base.device.facade import DeviceFacade
from taktik.core.social_media.instagram.actions.base.ipc import IPCEmitter
from taktik.core.social_media.instagram.ui.selectors.locales import set_active_locale
from taktik.core.social_media.instagram.workflows.common import comment_reading
from taktik.core.social_media.instagram.workflows.common.detection import read_visible_commenters
from taktik.core.social_media.instagram.workflows.scraping.list_strategy import (
    make_commenters_strategy,
    make_followers_strategy,
    make_likers_strategy,
)
from taktik.core.social_media.instagram.workflows.scraping.reactions import PostReactions, texts_by_author
from taktik.core.social_media.instagram.workflows.scraping.scraping_workflow import ScrapingWorkflow
from unit.paths import CORE
from unit.social_media.instagram.actions.atomic.interaction.sheet_phone import SheetPhone
from unit.social_media.instagram.services.likers_sheet_phone import TWO_LIKERS, LikersSheetPhone
from unit.social_media.instagram.services.profile_posts_phone import PKG, capture

POST = "https://www.instagram.com/p/AbC1/"
POST_COPIED = POST + "?igsh=AAAA"
LITHO = "ig410_en_comment_sheet_litho_bodies"


@pytest.fixture
def told(monkeypatch):
    lines = []
    monkeypatch.setattr(IPCEmitter, "emit_reaction_seen",
                        lambda username, **fields: lines.append({"username": username, **fields}))
    return lines


@pytest.fixture(autouse=True)
def _english_phone_no_waits(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *_: None)
    for silent in ("emit_profile_skipped", "emit_scraping_profile_visit", "emit_profile_captured"):
        monkeypatch.setattr(list_scraping.IPCEmitter, silent, lambda *_a, **_k: None)
    set_active_locale("en")
    yield
    set_active_locale(None)


# ------------------------------------------------------------------ one post, reading by reading


def _comments(told_texts, **kwargs):
    """A teller of comments whose texts are `told_texts`, changed by the test between two readings."""
    asked = []

    def read():
        asked.append(1)
        return dict(told_texts)

    return PostReactions("comment", POST, "author", read_texts=read, **kwargs), asked


def test_a_person_is_told_once_whatever_the_readings(told):
    likes = PostReactions("like", POST, "author")

    likes.hear(["ana", "bea"], new_screen=True)
    likes.hear(["ana", "bea"], new_screen=False)
    likes.hear(["Bea", "cleo"], new_screen=True)

    assert [line["username"] for line in told] == ["ana", "bea", "cleo"]
    assert told[0] == {"username": "ana", "kind": "like", "post_url": POST, "post_author": "author", "text": None}


def test_the_author_and_the_account_of_the_run_have_no_reaction(told):
    likes = PostReactions("like", POST, "author", is_run_account=lambda name: name == "me")

    likes.hear(["Author", "me", "ana"], new_screen=True)

    assert [line["username"] for line in told] == ["ana"]


def test_a_comment_whose_text_shows_on_the_next_screen_keeps_it(told):
    texts = {"ana": "How much is it?"}
    comments, _ = _comments(texts)

    comments.hear(["ana", "bea"], new_screen=True)
    assert [(line["username"], line["text"]) for line in told] == [("ana", "How much is it?")]

    texts["bea"] = "I was let down"
    comments.hear(["bea", "cleo"], new_screen=True)
    assert (told[1]["username"], told[1]["text"]) == ("bea", "I was let down")


def test_a_comment_never_read_is_told_without_its_text_and_the_log_says_so(told):
    heard = []
    sink = logger.add(heard.append, level="INFO", format="{message}")
    try:
        comments, _ = _comments({})
        comments.hear(["ana", "bea"], new_screen=True)
        comments.hear(["bea"], new_screen=True)
        assert [(line["username"], line["text"]) for line in told] == [("ana", None)]
        comments.close()
    finally:
        logger.remove(sink)

    assert [(line["username"], line["text"]) for line in told] == [("ana", None), ("bea", None)]
    assert len([line for line in heard if "could not be read" in line]) == 2


def test_the_texts_are_not_asked_again_on_a_screen_that_did_not_move(told):
    comments, asked = _comments({})

    comments.hear(["ana"], new_screen=True)
    comments.hear(["ana"], new_screen=False)

    assert len(asked) == 1


def test_a_text_never_reaches_the_log(told):
    heard = []
    sink = logger.add(heard.append, level=0)
    try:
        comments, _ = _comments({"ana": "a private sentence"})
        comments.hear(["ana"], new_screen=True)
        comments.close()
    finally:
        logger.remove(sink)

    assert told[0]["text"] == "a private sentence"
    assert not any("a private sentence" in line for line in heard)


def test_two_comments_of_one_person_are_one_text():
    assert texts_by_author([
        {"username": "Ana", "text": "Hello"}, {"username": "ana", "text": " "},
        {"username": "ana", "text": "How much?"}, {"username": "bea", "text": ""},
    ]) == {"ana": "Hello\nHow much?"}


# ------------------------------------------------------------------ through the production reading


class _Base:
    """A base that knows everybody."""

    db_path = ":memory:"

    def __getattr__(self, _name):
        return lambda *_a, **_k: True


def _scraping(phone, everybody_known=False):
    device = DeviceFacade(CloneAwareDeviceProxy(phone, PKG))
    workflow = object.__new__(ScrapingWorkflow)
    workflow.device = device
    workflow.logger = logger.bind(module="test-reactions")
    workflow.detection_actions = DetectionActions(device)
    workflow.scroll_actions = ScrollActions(device)
    workflow.config = {"rescrape_after_days": None if everybody_known else 0}
    workflow.scraped_profiles = []
    workflow._save_profile_immediately = lambda *_a, **_k: None
    workflow._local_db = _Base if everybody_known else lambda: SimpleNamespace(profile_has_picture=lambda _u: False)
    laps = iter(range(40))
    workflow._should_continue = lambda: next(laps, None) is not None
    return workflow


def _read_likers(everybody_known=False, post_url=POST_COPIED, strategy=make_likers_strategy):
    phone = LikersSheetPhone(capture(TWO_LIKERS), moves=False)
    workflow = _scraping(phone, everybody_known)
    scraped = workflow._scrape_list(max_count=10, source_type="POST_LIKER", source_name="post",
                                    source_post_url=post_url, strategy=strategy(workflow), post_author="author")
    return phone.likers_shown(), scraped


def test_the_likers_the_base_knows_are_told_though_none_is_scraped(told):
    likers, scraped = _read_likers(everybody_known=True)

    assert scraped == []
    assert sorted(line["username"] for line in told) == likers
    assert {(line["kind"], line["post_url"], line["text"]) for line in told} == {("like", POST, None)}


def test_a_list_of_followers_tells_no_reaction(told):
    _likers, scraped = _read_likers(strategy=make_followers_strategy)

    assert scraped and told == []


def test_a_post_whose_link_is_unknown_tells_no_reaction(told):
    _likers, scraped = _read_likers(post_url=None)

    assert scraped and told == []


def test_the_comments_still_waiting_at_the_end_of_the_list_are_told(told):
    def commenters(workflow):
        return dataclasses.replace(make_likers_strategy(workflow), reaction="comment", read_texts=dict)

    people, _scraped = _read_likers(strategy=commenters)

    assert people and sorted(line["username"] for line in told) == people
    assert {(line["kind"], line["text"]) for line in told} == {("comment", None)}


def test_the_commenters_are_told_with_what_they_wrote(told, monkeypatch):
    dumpsys = (CORE / f"tests/unit/social_media/instagram/fixtures/{LITHO}.dumpsys.txt").read_text(encoding="utf-8")
    monkeypatch.setattr(comment_reading, "run_adb_shell_process",
                        lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=dumpsys, stderr=""))
    xml = capture(f"{LITHO}.xml")
    phone = SheetPhone(xml, xml)
    phone.serial = "PHONE"
    strategy = make_commenters_strategy(SimpleNamespace(
        device=BaseDeviceFacade(phone), logger=logger, scroll_actions=None))
    expected = texts_by_author(comment_reading.parse_litho_comments(dumpsys))

    people = [row["username"] for row in strategy.get_visible()]
    comments = PostReactions(strategy.reaction, POST, None, strategy.read_texts)
    comments.hear(people, new_screen=True)
    comments.close()

    # The third author is at the edge of the screen, its body in neither source: told without it.
    assert people == ["name_1", "name_2", "name_3"] and [line["username"] for line in told] == people
    assert all(line["kind"] == "comment" and line["text"] == expected.get(line["username"]) for line in told)
    assert sorted(expected) == ["name_1", "name_2"]


def test_a_447_thread_tells_its_authors_with_their_texts(told):
    set_active_locale("fr")
    xml = capture("ig447_fr_comment_sheet.xml")
    device = BaseDeviceFacade(SheetPhone(xml, xml))
    strategy = make_commenters_strategy(SimpleNamespace(device=device, logger=logger, scroll_actions=None))

    comments = PostReactions(strategy.reaction, POST, None, strategy.read_texts)
    comments.hear([row["username"] for row in read_visible_commenters(device, logger)], new_screen=True)
    comments.close()

    texts = {line["username"]: line["text"] for line in told}
    assert texts["user_1"] == "name_2 ❤️"
    # The last row shows its author above the bottom edge, its text below it.
    assert texts["user_7"] is None and len(texts) == 6


@pytest.mark.parametrize("screen, locale, author", [
    ("ig410_fr_reel_viewer.xml", "fr", "user_1"),
    ("ig447_fr_reel_open.xml", "fr", "name_1"),
    ("ig410_en_reel_viewer.xml", "en", "name_14"),
    ("ig410_fr_post_opened_from_grid.xml", "fr", "name_3"),
    ("ig447_fr_post_opened_from_search_profile.xml", "fr", "name_21"),
    ("ig410_en_followers_list.xml", "en", None),
])
def test_the_author_of_the_open_post(screen, locale, author):
    set_active_locale(locale)
    xml = capture(screen)

    assert _scraping(SheetPhone(xml, xml))._read_open_post_author() == author
