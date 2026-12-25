"""A carousel is published whole, in the caller's order, or not at all.

Read on phones (Instagram 410.0.0.53.71) and replayed here on their real dumps, anonymized:

- three slides pushed as 01, 02, 03 were published as 03, 02, 01: the gallery grid is date-sorted
  DESCENDING, so grid #1 is the media pushed LAST, and Instagram numbers the pages in TAP ORDER;
- on an Instagram in French the bot looked for "Selected media number": it counted 0 page out of 5,
  no carousel could be published, and the thumbnail Instagram selects on its own stayed page 1;
- a tap that found nothing left four pages out of five, in the wrong order: two selected media were
  enough to go on;
- the grid scrolled by a row on its own after a tap: the positions counted from the first thumbnail
  on screen named older media, which were selected in place of the ones just pushed;
- Instagram crops the gallery preview to a square at every opening: a 4:5 page lost its top and
  its bottom.
"""
import time

import pytest
from lxml import etree
from uiautomator2.xpath import XPathEntry

from taktik.core.shared.device.ui_dump import parse_bounds
from taktik.core.social_media.instagram.ui.selectors.locales import set_active_locale
from taktik.core.social_media.instagram.ui.selectors.surfaces.content_creation import (
    CONTENT_CREATION_SELECTORS as CC,
)
from taktik.core.social_media.instagram.workflows.publish import post_workflow
from taktik.core.social_media.instagram.workflows.publish.post_workflow import InstagramPostWorkflow
from unit.paths import CORE

FIXTURES = CORE / "tests/unit/social_media/instagram/fixtures"


def _screen(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


PREVIEW = _screen("ig410_fr_new_post_gallery_photo_preview.xml")
COMPLETE = _screen("ig410_fr_new_post_gallery_carousel_complete.xml")
INCOMPLETE = _screen("ig410_fr_new_post_gallery_carousel_incomplete.xml")
COMPLETE_EN = _screen("ig410_en_new_post_gallery_carousel_complete.xml")
SCROLLED = _screen("ig410_fr_new_post_gallery_scrolled.xml")

#: The grid of these captures: four cells a row, the first one of the first row being the camera.
CELLS_PER_ROW = 4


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
    monkeypatch.setattr(post_workflow, "human_drag_between_raw", lambda device, *a, **k: device.drag(device, *a, **k))
    set_active_locale("fr")
    yield
    set_active_locale(None)


class _Gallery:
    """uiautomator2 on the gallery of a new post. The trees are the two captures (preview, then
    multi-select); a tap answers as the phone did: the previewed media is selected when multi-select
    opens, a selected media is only previewed by a first tap and deselected by the next one, the
    crop button exists out of multi-select only. `slips`: the taps on the grid, by rank, after which
    the grid scrolls by a row and hides its camera tile, until a drag brings it back."""

    wait_timeout = 0.0

    def __init__(self, lost_taps=(), crop_button=True, slips=()):
        self.multi, self.previewed, self.pages, self.whole = False, 1, [], False
        self.grid_taps, self.crop_taps, self.drags = [], 0, 0
        self.scrolled, self.slips = False, slips
        self.lost_taps = list(lost_taps)
        self.crop_button = crop_button
        self.xpath = XPathEntry(self)

    def _tree(self):
        root = etree.fromstring((COMPLETE if self.multi else PREVIEW).encode("utf-8"))
        position = self._first_position() - 1
        for node in list(root.iter("node")):
            resource_id = node.get("resource-id", "")
            if self.scrolled and resource_id.endswith("gallery_picker_grid_item_container"):
                resource_id = "com.instagram.android:id/gallery_grid_item_thumbnail"
                node.set("resource-id", resource_id)
            if resource_id.endswith("gallery_grid_item_thumbnail"):
                position += 1
                page = self.pages.index(position) + 1 if position in self.pages else None
                node.set("content-desc", f"Contenus multimédias sélectionnés\u00a0: {page} Miniature"
                         if page else "Désélectionné Miniature")
            elif resource_id.endswith("croptype_toggle_button") and not self.crop_button:
                node.getparent().remove(node)
        return root

    def _first_position(self):
        """The media of the first thumbnail on screen, 1 being the newest."""
        return CELLS_PER_ROW if self.scrolled else 1

    def drag(self, _device, start, end, **_kwargs):
        assert end[1] > start[1], "the finger goes down to come back to the top"
        self.drags += 1
        self.scrolled = False
        return True

    def dump_hierarchy(self, *_a, **_k):
        return etree.tostring(self._tree(), encoding="unicode")

    def app_current(self):
        return {"package": "com.instagram.android", "activity": ""}

    def window_size(self):
        return 1080, 2160

    def long_click(self, x, y, _duration=0.0):
        self.click(x, y)

    def click(self, x, y):
        position = self._first_position() - 1
        for node in self._tree().iter("node"):
            resource_id = node.get("resource-id", "").split("/")[-1]
            thumbnail = resource_id == "gallery_grid_item_thumbnail"
            position += thumbnail
            x0, y0, x1, y1 = parse_bounds(node.get("bounds")) or (0, 0, 0, 0)
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                continue
            if thumbnail:
                self._tap_thumbnail(position)
                self.scrolled = self.scrolled or len(self.grid_taps) in self.slips
                return None
            if resource_id == "croptype_toggle_button":
                self.crop_taps += 1
                self.whole = not self.whole
                return None
            if resource_id == "multi_select_slide_button_alt":
                self.multi = not self.multi
                self.pages = [self.previewed] if self.multi else []
                return None
        return None

    def _tap_thumbnail(self, position):
        self.grid_taps.append(position)
        if self.multi and position in self.lost_taps:
            self.lost_taps.remove(position)
            return
        if self.multi and position not in self.pages:
            self.pages.append(position)
        elif self.multi and self.previewed == position:
            self.pages.remove(position)
        self.previewed = position


def _workflow(phone):
    lines = []
    workflow = InstagramPostWorkflow(phone, "lab", package_name="com.instagram.android", post_type="carousel",
                                     log=lambda level, message: lines.append((level, message)),
                                     status=lambda *_a: None)
    workflow.lines = lines
    return workflow


class _Still(_Gallery):
    """A phone that shows one capture, whatever is tapped."""

    def __init__(self, xml):
        super().__init__()
        self.xml = xml

    def dump_hierarchy(self, *_a, **_k):
        if self.xml is None:
            raise RuntimeError("the phone does not answer")
        return self.xml


@pytest.mark.parametrize("count", [2, 3, 5, 10])
def test_the_pages_come_out_in_the_order_of_the_caller(count):
    """Grid #count is the FIRST media the caller gave: it must be page 1."""
    phone = _Gallery()
    assert _workflow(phone)._select_carousel(count) is True
    assert phone.pages == list(range(count, 0, -1))


def test_the_pages_are_shown_whole():
    phone = _Gallery()
    assert _workflow(phone)._select_carousel(5) is True
    assert phone.whole and phone.crop_taps == 1


def test_a_media_without_a_crop_button_is_still_selected():
    phone = _Gallery(crop_button=False)
    assert _workflow(phone)._select_carousel(3) is True
    assert phone.crop_taps == 0


def test_a_lost_tap_is_made_good_by_a_second_walk():
    phone = _Gallery(lost_taps=[3])
    assert _workflow(phone)._select_carousel(5) is True
    assert phone.pages == [5, 4, 3, 2, 1]
    assert phone.crop_taps == 1, "a second tap on the crop button would crop the pages again"


@pytest.mark.parametrize("slips", [(1,), (2,), (3,), (1, 3, 5)])
def test_a_grid_that_scrolls_on_its_own_does_not_change_the_media(slips):
    phone = _Gallery(slips=slips)
    assert _workflow(phone)._select_carousel(5) is True
    assert phone.pages == [5, 4, 3, 2, 1]
    assert phone.drags >= len(slips)


def test_a_gallery_that_does_not_come_back_to_its_top_is_refused(monkeypatch):
    phone = _Gallery(slips=(1,))
    monkeypatch.setattr(phone, "drag", lambda *_a, **_k: True)
    workflow = _workflow(phone)
    assert workflow._select_carousel(5) is False
    assert phone.grid_taps[:1] == [5] and not set(phone.pages) & {6, 7, 8}


def test_an_incomplete_carousel_is_refused():
    """Four pages out of five were enough to go on, and to publish."""
    phone = _Gallery(lost_taps=[3, 3])
    workflow = _workflow(phone)
    assert workflow._select_carousel(5) is False
    assert any(level == "warning" and "expected" in message for level, message in workflow.lines)


def test_the_captures_are_read_page_by_page():
    assert _workflow(_Still(COMPLETE))._carousel_pages() == {1: 5, 2: 4, 3: 3, 4: 2, 5: 1}
    assert _workflow(_Still(INCOMPLETE))._carousel_pages() == {1: 1, 2: 4, 4: 3, 5: 2}
    assert _workflow(_Still(PREVIEW))._carousel_pages() == {}
    assert _workflow(_Still(SCROLLED))._carousel_pages() is None, "older media are on screen"
    set_active_locale("en")
    assert _workflow(_Still(COMPLETE_EN))._carousel_pages() == {1: 2, 2: 1}


def test_a_carousel_is_complete_only_with_every_page_in_its_place():
    assert _workflow(_Still(COMPLETE))._carousel_is_complete(5) is True
    assert _workflow(_Still(COMPLETE))._carousel_is_complete(4) is False
    assert _workflow(_Still(INCOMPLETE))._carousel_is_complete(5) is False


def test_a_screen_that_is_not_read_does_not_prove_a_carousel():
    workflow = _workflow(_Still(None))
    assert workflow._carousel_pages() is None
    assert workflow._carousel_is_complete(2) is False


def test_the_selected_thumbnails_are_found_in_the_language_of_the_app():
    for language, xml, selected in (("fr", COMPLETE, 5), ("en", COMPLETE_EN, 2), (None, COMPLETE, 5)):
        set_active_locale(language)
        assert len(_Still(xml).xpath(CC.selected_media_xpath()).all()) == selected, language


def test_a_single_photo_is_shown_whole_too(monkeypatch):
    phone = _Gallery()
    workflow = _workflow(phone)
    workflow.post_type = "post"
    monkeypatch.setattr(workflow, "_push_all", lambda _paths: True)
    monkeypatch.setattr(workflow, "_launch_and_home", lambda: None)
    monkeypatch.setattr(workflow, "_open_creation_and_gallery", lambda: None)
    monkeypatch.setattr(workflow, "_compose_and_share", lambda *_a: {"success": True, "confirmed": False})
    assert workflow.execute(media_paths=[__file__])["success"] is True
    assert phone.grid_taps == [1] and phone.whole
