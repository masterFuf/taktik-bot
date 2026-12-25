"""A publication gets past what Instagram draws over its buttons, and says only what the screen proves.

Four stops of a reel publication, each read on a Pixel 3 (Instagram 410.0.0.53.71, French) and
replayed here on its real dump, anonymized:

- the home header drawn with `action_bar_left_button`: none of the "+" selectors found it, the
  publication stopped on `create_not_found`;
- the promotional sheet laid over the video editor ("Edits"): the editor's Next stays in the tree
  under the sheet's action, the tap opened the Play Store, the publication stopped on
  `composer_not_reached` (same sheet in English on another phone);
- the video editor left open by that failure: Back does not leave it, every later publication
  stopped on `create_not_found`;
- the suggestions Instagram lists while the cursor is on a hashtag: over a long caption the list
  covers the caption editor's "OK", the tap took a suggestion and Share never showed.

Then the verdict: a screen that cannot be read, or another app in front, is not a share.
And its wait: on a weak mobile network the upload of a reel lasted seven minutes, the bot stopped
looking after three with the "Sharing to Reels..." snackbar still up, and gave the phone back.
"""

import time

import pytest
from lxml import etree
from uiautomator2.xpath import XPathEntry

from taktik.core.shared.device.snapshot import ScreenSnapshot
from taktik.core.shared.device.ui_dump import parse_bounds
from taktik.core.social_media.instagram.actions.atomic.interaction.information_window import (
    acknowledge_information_windows,
)
from taktik.core.social_media.instagram.ui.selectors.locales import set_active_locale
from taktik.core.social_media.instagram.ui.selectors.shell.popups import POPUP_SELECTORS
from taktik.core.social_media.instagram.ui.selectors.surfaces.content_creation import (
    CONTENT_CREATION_SELECTORS as CC,
)
from taktik.core.social_media.instagram.workflows.publish import post_workflow
from taktik.core.social_media.instagram.workflows.publish.post_workflow import InstagramPostWorkflow
from unit.paths import CORE

PKG = "com.instagram.android"
FIXTURES = CORE / "tests/unit/social_media/instagram/fixtures"


def _screen(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


HOME = _screen("ig410_fr_home_feed.xml")
HOME_CREATE_IN_ACTION_BAR = _screen("ig410_fr_home_feed_create_in_action_bar.xml")
SHEET = {"fr": _screen("ig410_fr_reel_editor_promo_sheet.xml"),
         "en": _screen("ig410_en_reel_editor_promo_sheet.xml")}
EDITOR = _screen("ig410_en_reel_editor.xml")
COMPOSER = _screen("ig410_en_new_reel_composer_download_nux.xml")
HASHTAG_LIST_OVER_OK = _screen("ig410_fr_reel_caption_hashtag_list_over_ok.xml")
HASHTAG_CLOSED = _screen("ig410_fr_reel_caption_hashtag_closed.xml")
PENDING_ROW = _screen("ig410_en_feed_pending_post.xml")
REELS_UPLOADING = _screen("ig410_en_reel_viewer.xml")

#: Another app in front of Instagram, as `app_current()` names it.
PLAY_STORE = "com.android.vending"


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    """Waits cost nothing: `sleep` moves the clock the loops read."""
    now = [1000.0]

    def read():
        now[0] += 0.01
        return now[0]

    monkeypatch.setattr(time, "sleep", lambda seconds=0.0: now.__setitem__(0, now[0] + float(seconds)))
    monkeypatch.setattr(time, "time", read)
    monkeypatch.setattr(time, "monotonic", read)
    monkeypatch.setattr(post_workflow, "capture_screen_snapshot", lambda *_a, **_k: None)
    set_active_locale(None)
    yield
    set_active_locale(None)


def _box(xml, selector):
    found = ScreenSnapshot(xml).first(selector)
    return found.bounds if found is not None else None


def _inside(box, x, y):
    return bool(box) and box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _action_box(xml):
    """The sheet's one action, "Get App"."""
    for node in etree.fromstring(xml.encode("utf-8")).iter("node"):
        if node.get("resource-id", "").endswith("igds_button"):
            return parse_bounds(node.get("bounds"))
    raise AssertionError("no action on this sheet")


class _Phone:
    """uiautomator2 as the publication touches it. `on_tap(phone, x, y)` answers a tap on what is
    drawn at that point, which is not always the element the tree still holds there."""

    wait_timeout = 0.0

    def __init__(self, xml, on_tap=None, package=PKG):
        self.xml = xml
        self.package = package
        self.on_tap = on_tap or (lambda *_a: None)
        self.taps = []
        self.stops = []
        self.starts = []
        self.xpath = XPathEntry(self)

    def dump_hierarchy(self, *_a, **_k):
        if self.xml is None:
            raise RuntimeError("the phone does not answer")
        return self.xml

    def app_current(self):
        return {"package": self.package, "activity": ""}

    def window_size(self):
        return 1080, 2160

    def click(self, x, y):
        self.taps.append((x, y))
        self.on_tap(self, x, y)

    def long_click(self, x, y, _duration=0.0):
        self.click(x, y)

    def press(self, *_a):
        return True

    def app_stop(self, package):
        self.stops.append(package)

    def app_start(self, package):
        self.starts.append(package)


def _workflow(phone, **kwargs):
    lines = []
    workflow = InstagramPostWorkflow(phone, "lab", package_name=PKG, post_type="reel",
                                     log=lambda level, message: lines.append((level, message)),
                                     status=lambda *_a: None, **kwargs)
    workflow.lines = lines
    return workflow


# --- the "+" of the home header ------------------------------------------------------------------


def test_the_create_button_is_found_on_both_home_headers():
    set_active_locale("fr")
    for home in (HOME, HOME_CREATE_IN_ACTION_BAR):
        box = _box(home, CC.create_button_flow_xpaths())
        assert box is not None
        # Top left of the header, never the logo nor the notifications.
        assert box[2] <= 140 and box[3] <= 260


def test_the_header_button_is_only_the_create_button_beside_the_logo():
    """The same place holds other buttons on other screens: only the home header has the logo."""
    header_button = CC.create_button_xpaths[-1]
    found = [path.name for path in FIXTURES.glob("*.xml")
             if "action_bar_left_button" in path.read_text(encoding="utf-8")
             and _box(path.read_text(encoding="utf-8"), header_button)]
    assert found == ["ig410_fr_home_feed_create_in_action_bar.xml"]
    without_logo = HOME_CREATE_IN_ACTION_BAR.replace("title_logo", "title_text")
    assert _box(without_logo, header_button) is None


# --- the promotional sheet over the video editor --------------------------------------------------


def _editor_under_a_sheet(sheet):
    """The editor's Next opens the caption screen; under the sheet, the same point is its action."""
    action, close = _action_box(sheet), _box(sheet, POPUP_SELECTORS.promo_sheet_close)

    def on_tap(phone, x, y):
        if phone.xml == sheet:
            if _inside(action, x, y):
                phone.package, phone.xml = PLAY_STORE, HOME
            elif _inside(close, x, y):
                phone.xml = EDITOR
        elif phone.xml == EDITOR and _inside(_box(EDITOR, CC.next_button_xpaths()), x, y):
            phone.xml = COMPOSER
    return on_tap


@pytest.mark.parametrize("language", ["fr", "en"])
def test_next_stays_in_the_tree_under_the_action_of_the_sheet(language):
    """What the stop came from: the tap meant for Next lands on "Get App"."""
    set_active_locale(language)
    left, top, right, bottom = _box(SHEET[language], CC.next_button_xpaths())
    assert _inside(_action_box(SHEET[language]), (left + right) // 2, (top + bottom) // 2)


@pytest.mark.parametrize("language", ["fr", "en"])
def test_the_sheet_is_closed_without_its_action_and_the_caption_screen_reached(language):
    # Both languages at once, as before the app language is read.
    phone = _Phone(SHEET[language], _editor_under_a_sheet(SHEET[language]))
    workflow = _workflow(phone)

    assert workflow._advance_to_composer() is None

    assert phone.xml == COMPOSER
    assert phone.package == PKG
    assert workflow.information_windows_acknowledged == 1


def test_a_sheet_that_comes_up_late_is_never_tapped_through(monkeypatch):
    """The sheet comes up after the look for windows, before the tap on Next: nothing is tapped on
    that turn, the next one closes it."""
    phone = _Phone(SHEET["fr"], _editor_under_a_sheet(SHEET["fr"]))
    workflow = _workflow(phone)
    look = workflow._acknowledge_information_windows
    looks = []

    def first_look_sees_nothing(*args, **kwargs):
        looks.append(1)
        return post_workflow.InformationWindows() if len(looks) == 1 else look(*args, **kwargs)

    monkeypatch.setattr(workflow, "_acknowledge_information_windows", first_look_sees_nothing)

    assert workflow._advance_to_composer() is None
    assert phone.package == PKG
    assert phone.xml == COMPOSER


def test_a_sheet_whose_way_out_is_not_known_is_left_alone_and_named():
    phone = _Phone(SHEET["fr"].replace("Fermer le module", "Autre chose"), lambda *_a: None)
    workflow = _workflow(phone)

    err = workflow._advance_to_composer()

    assert err["error_type"] == "information_window_unanswered"
    assert phone.taps == []


def test_a_sheet_the_tap_did_not_close_is_said():
    phone = _Phone(SHEET["fr"], lambda *_a: None)

    outcome = acknowledge_information_windows(phone, wait_s=1.0)

    assert outcome.acknowledged == 0
    assert not outcome.ok


def test_an_app_opened_over_instagram_is_named_when_the_caption_screen_is_not_reached():
    phone = _Phone(HOME, package=PLAY_STORE)

    err = _workflow(phone)._advance_to_composer()

    assert err["error_type"] == "composer_not_reached"
    assert PLAY_STORE in err["message"]


# --- Instagram left on the editor by a failed publication ------------------------------------------


@pytest.fixture
def _selectors_matched(monkeypatch):
    monkeypatch.setattr(InstagramPostWorkflow, "_match_selectors_to_the_app", lambda self: None)


def test_instagram_left_on_the_editor_is_restarted_and_home_reached(_selectors_matched):
    class LeftOnTheEditor(_Phone):
        def app_stop(self, package):
            super().app_stop(package)
            self.xml = None

        def app_start(self, package):
            super().app_start(package)
            self.xml = self.xml or HOME

    phone = LeftOnTheEditor(EDITOR)
    _workflow(phone)._launch_and_home()

    assert phone.stops == [PKG]
    assert phone.starts == [PKG, PKG]
    assert phone.xml == HOME


def test_instagram_already_at_home_is_not_restarted(_selectors_matched):
    """A restart would cut an upload still running."""
    phone = _Phone(HOME)
    _workflow(phone)._launch_and_home()

    assert phone.stops == []


# --- the hashtag suggestions over the caption editor's "OK" ----------------------------------------


def test_the_hashtag_list_covers_ok():
    """What the stop came from: the list is the topmost window where "OK" still stands in the tree."""
    ok = _box(HASHTAG_LIST_OVER_OK, CC.caption_confirm_xpaths())
    suggestions = _box(HASHTAG_LIST_OVER_OK, "//android.widget.ListView")
    assert _inside(suggestions, (ok[0] + ok[2]) // 2, (ok[1] + ok[3]) // 2)
    assert _box(HASHTAG_CLOSED, "//android.widget.ListView") is None


class _Keyboard:
    """What the caption editor shows once the text is typed: the list while the cursor is on a tag."""

    def __init__(self, phone):
        self.phone = phone
        self.typed = None

    def _ensure_taktik_keyboard(self):
        return True

    def type_text(self, text, clear_first=False, human_typing=False):
        self.typed = text
        on_a_tag = not text.endswith((" ", "\n")) and text.split()[-1][0] in "#@"
        self.phone.xml = HASHTAG_LIST_OVER_OK if on_a_tag else HASHTAG_CLOSED
        return True


@pytest.mark.parametrize("caption", [
    "Trois lignes.\n\n#premier #dernier", "Avec @un.compte", "Sans rien à la fin."])
def test_the_caption_editor_is_closed_with_ok_whatever_the_caption_ends_on(caption):
    def on_tap(phone, x, y):
        if phone.xml == HASHTAG_LIST_OVER_OK:
            raise AssertionError("the tap took a suggestion")
        if phone.xml == HASHTAG_CLOSED and _inside(_box(HASHTAG_CLOSED, CC.caption_confirm_xpaths()), x, y):
            phone.xml = COMPOSER

    phone = _Phone(COMPOSER, on_tap)
    workflow = _workflow(phone)
    keyboard = workflow._a["kb"] = _Keyboard(phone)

    assert workflow._fill_caption(caption) is True

    assert phone.xml == COMPOSER
    assert keyboard.typed.rstrip() == caption
    assert keyboard.typed.endswith(" ") == (caption.split()[-1][0] in "#@")


# --- the verdict ---------------------------------------------------------------------------------


@pytest.mark.parametrize("xml, package, verdict", [
    (HOME, PKG, "shared"),
    (PENDING_ROW, PKG, "shared"),
    (COMPOSER, PKG, "not_committed"),
    (HOME, PLAY_STORE, "unseen"),
    (None, PKG, "unseen"),
], ids=["home", "upload row", "composer still open", "another app in front", "screen not read"])
def test_the_share_is_what_the_screen_proves(xml, package, verdict):
    assert _workflow(_Phone(xml, package=package))._wait_for_publish_commit() == verdict


class _AtTheShareButton(InstagramPostWorkflow):
    """The real verdicts and result; the way to the share button left out."""

    def _advance_to_composer(self, max_taps=3):
        return None

    def _fill_caption(self, text):
        return True

    def _tap(self, selectors, timeout=4.0, keep_out=None):
        return True


def _share_on(phone):
    workflow = _AtTheShareButton(phone, "lab", package_name=PKG, post_type="reel",
                                 log=lambda *_a: None, status=lambda *_a: None)
    return workflow._compose_and_share("caption", [])


@pytest.mark.parametrize("phone", [_Phone(HOME, package=PLAY_STORE), _Phone(None)],
                         ids=["another app in front", "screen not read"])
def test_a_share_nobody_saw_is_neither_a_success_nor_an_invitation_to_publish_again(phone):
    result = _share_on(phone)

    assert result["success"] is False
    assert result["error_type"] == "publish_unverified"
    assert "profile" in result["message"]


def test_a_reel_whose_upload_end_was_not_seen_is_not_said_published():
    result = _share_on(_Phone(HOME))

    assert result["success"] is True
    assert result["confirmed"] is False
    assert "not confirmed" in result["message"]


def test_an_upload_row_hidden_by_another_app_is_not_an_upload_that_ended():
    class LeavesInstagram(_Phone):
        """The pending row, then the Play Store in front of it."""

        def __init__(self):
            super().__init__(PENDING_ROW)
            self.reads = 0

        def dump_hierarchy(self, *_a, **_k):
            self.reads += 1
            if self.reads > 2:
                self.package, self.xml = PLAY_STORE, HOME
            return self.xml

    assert _workflow(LeavesInstagram())._wait_for_upload_confirmation() is False


class _Uploading(_Phone):
    """The Reels tab with its upload snackbar until `ends_after` seconds, then `then` (None: the
    phone does not answer), in front of `package`."""

    def __init__(self, ends_after, then=HOME, package=PKG):
        super().__init__(REELS_UPLOADING)
        self.started = time.monotonic()
        self.ends_after = ends_after
        self.then = then
        self.then_package = package

    def elapsed(self):
        return time.monotonic() - self.started

    def dump_hierarchy(self, *_a, **_k):
        if self.elapsed() > self.ends_after:
            self.package, self.xml = self.then_package, self.then
        return super().dump_hierarchy()


def test_an_upload_still_on_screen_is_waited_for_past_three_minutes():
    phone = _Uploading(ends_after=430)
    said = []
    workflow = InstagramPostWorkflow(phone, "lab", package_name=PKG, post_type="reel",
                                     log=lambda level, message: said.append(message),
                                     status=lambda *_a: None)

    assert workflow._wait_for_upload_confirmation() is True
    assert 430 < phone.elapsed() < 445
    assert len([line for line in said if "still uploading" in line]) == 7


def test_an_upload_that_never_ends_is_not_waited_for_without_end():
    phone = _Uploading(ends_after=10 ** 6)

    assert _workflow(phone)._wait_for_upload_confirmation() is False
    assert phone.elapsed() == pytest.approx(post_workflow.UPLOAD_LONGEST_S, rel=0.05)


@pytest.mark.parametrize("then, package", [(HOME, PLAY_STORE), (None, PKG)],
                         ids=["another app in front", "screen not read"])
def test_an_upload_lost_from_sight_is_not_waited_for_as_if_it_were_seen(then, package):
    phone = _Uploading(ends_after=60, then=then, package=package)

    assert _workflow(phone)._wait_for_upload_confirmation() is False
    assert 60 + 170 < phone.elapsed() < 60 + 200
