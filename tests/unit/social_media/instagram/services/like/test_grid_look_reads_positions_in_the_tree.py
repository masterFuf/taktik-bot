"""The look at a profile's grid sends the rows fully on screen and maps every rating to a grid position
read in the tree, never one the model says.

The screens are real captures, anonymized: one profile's grid during the pre-scroll of its posts (Instagram
410 in French on a Pixel 3a, 1080x2220): on arrival, its first row cut by the bottom of the screen under a
tall header; its header folded, rows 1 to 3 whole and row 4 cut; further down, row 4 cut at the top, rows 5
to 7 whole. The screenshot is a plain grey frame of the screen's size: what is checked is where the picture
is cut and how big it is sent, not what it shows. The model is faked: no call leaves the machine.
"""

from __future__ import annotations

import json

import pytest
from PIL import Image

import taktik.core.shared.vision.capture as capture_module
from taktik.core.ai import openrouter_policy as policy
from taktik.core.ai.look import Place
from taktik.core.ai.providers.openrouter import AIService
from taktik.core.ai.seeing import UNAVAILABLE_NO_IMAGE
from taktik.core.clone.device.proxy import CloneAwareDeviceProxy
from taktik.core.social_media.instagram.actions.base.device.facade import DeviceFacade
from taktik.core.social_media.instagram.services.like.grid_look import (
    REVEAL_CONTEXT,
    look_at_profile_grid,
)
from unit.ai_comment_models import FakeModels
from unit.paths import CORE

IG = "com.instagram.android"
FIXTURES = CORE / "tests/unit/social_media/instagram/fixtures"
ARRIVAL = "ig410_fr_profile_grid_prescroll_a_arrival.xml"            # row 1 cut under the header
HEADER_FOLDED = "ig410_fr_profile_grid_prescroll_b_header_folded.xml"  # rows 1-3 whole, row 4 cut
FURTHER = "ig410_fr_profile_grid_prescroll_c_loading_more.xml"        # row 4 cut, rows 5-7 whole


def capture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class _Phone:
    """The captures, in order: the walk's scroll shows the next. Every dump after a screenshot can be
    made to show another capture (`moves_after_screenshot`), as a grid still moving would."""

    wait_timeout = 1.0
    info = {"displayWidth": 1080, "displayHeight": 2220}

    def __init__(self, names, moves_after_screenshot=None):
        self.captures = [capture(name) for name in names]
        self.shown = 0
        self.moves = list(moves_after_screenshot or [])
        self.screenshots = 0

    def dump_hierarchy(self, *_a, **_k):
        return self.captures[self.shown]

    def screenshot(self, *_a, **_k):
        self.screenshots += 1
        if self.moves:
            self.captures[self.shown] = capture(self.moves.pop(0))
        return Image.new("RGB", (1080, 2220), (128, 128, 128))

    def window_size(self):
        return 1080, 2220

    def app_current(self):
        return {"package": IG}


class _Walk:
    """The walk of a profile's posts as the look uses it: its device and its grid scroll."""

    def __init__(self, phone, scroll_moves=True):
        self.phone = phone
        self.device = DeviceFacade(CloneAwareDeviceProxy(phone, IG))
        self.scroll_moves = scroll_moves
        self.scrolls = []

    def _session_grid_scroll(self, context, distance_ratio, coast=False):
        self.scrolls.append((context, distance_ratio, coast))
        if not self.scroll_moves:
            return False
        self.phone.shown = min(self.phone.shown + 1, len(self.phone.captures) - 1)
        return True


def _service(reply):
    ai = AIService(api_key="test-key")
    models = FakeModels({policy.MODEL_LOOK: reply})
    ai.vision_completion = models
    return ai, models


def _answer(*places, sensitivity="none"):
    return json.dumps({"items": [{"row": row, "column": column, "shows": f"case {row}-{column}",
                                  "sensitivity": sensitivity, "relevant": True} for row, column in places]})


@pytest.fixture(autouse=True)
def _pictures_in(tmp_path, monkeypatch):
    monkeypatch.setattr(capture_module.tempfile, "gettempdir", lambda: str(tmp_path))


NINE = [(row, column) for row in (1, 2, 3) for column in (1, 2, 3)]


def test_three_whole_rows_are_sent_without_a_gesture_and_rated_by_their_positions():
    walk = _Walk(_Phone([HEADER_FOLDED]))
    ai, models = _service(_answer(*NINE))

    grid = look_at_profile_grid(walk, ai, account_persona={"niche": "coiffure"}, app_language="fr", author="p")

    assert walk.scrolls == []
    assert grid.look.available and len(grid.look.items) == 9
    assert sorted(cell.position for cell in grid.cells.values()) == list(range(1, 10))
    assert grid.framing.crop_box == (0, 366, 1080, 1803)
    assert grid.framing.item_edge_px == 191
    with Image.open(grid.picture_path) as sent:
        assert sent.size == grid.framing.size == (577, 768)
    assert "- row 3: columns 1, 2, 3" in models.calls[0]["user"]
    assert "row 4" not in models.calls[0]["user"]


def test_a_grid_still_under_the_header_is_revealed_by_the_walks_scroll_once():
    walk = _Walk(_Phone([ARRIVAL, HEADER_FOLDED]))
    ai, _models = _service(_answer(*NINE))

    grid = look_at_profile_grid(walk, ai)

    assert walk.scrolls == [(REVEAL_CONTEXT, 0.30, False)]
    assert grid.scrolled and grid.framing.rows_sent == 3


def test_rows_lower_in_the_grid_keep_their_own_positions():
    """Rows 5 to 7 are rows 1 to 3 of the picture: the rating of picture row 1 is post 13."""
    walk = _Walk(_Phone([FURTHER]))
    ai, _models = _service(_answer((1, 1), (3, 3)))

    grid = look_at_profile_grid(walk, ai)

    details = grid.details()
    rated = {cell["position"]: cell for cell in details["cells"] if cell["rated"]}
    assert set(rated) == {13, 21}
    assert rated[13]["row"] == 5 and rated[13]["column"] == 1
    assert sorted(cell["position"] for cell in details["cells"]) == list(range(13, 22))
    assert len([cell for cell in details["cells"] if not cell["rated"]]) == 7


def test_a_position_the_model_invents_is_rejected_and_maps_to_no_post():
    walk = _Walk(_Phone([HEADER_FOLDED]))
    ai, _models = _service(_answer((1, 1), (4, 1), (2, 5)))

    grid = look_at_profile_grid(walk, ai)

    assert [grid.cells[item.place].position for item in grid.look.items] == [1]
    assert len(grid.look.rejected) == 2


def test_no_whole_row_and_no_scroll_that_moves_is_no_look_and_no_call():
    walk = _Walk(_Phone([ARRIVAL]), scroll_moves=False)
    ai, models = _service(_answer(*NINE))

    grid = look_at_profile_grid(walk, ai)

    assert models.calls == []
    assert grid.look.unavailable == UNAVAILABLE_NO_IMAGE
    assert grid.details()["cells"] == []


def test_a_grid_that_moves_while_it_is_captured_is_captured_again_then_given_up():
    still_moving = _Phone([HEADER_FOLDED], moves_after_screenshot=[FURTHER, HEADER_FOLDED])
    ai, models = _service(_answer(*NINE))

    grid = look_at_profile_grid(_Walk(still_moving), ai)

    assert still_moving.screenshots == 2
    assert models.calls == [] and grid.look.unavailable == UNAVAILABLE_NO_IMAGE


def test_an_adult_post_says_the_profile_is_left():
    walk = _Walk(_Phone([HEADER_FOLDED]))
    ai, _models = _service(_answer((2, 2), sensitivity="adult"))

    details = look_at_profile_grid(walk, ai).details()

    assert details["leave_profile"] is True and details["comment_forbidden"] is True
    assert Place(2, 2) in look_at_profile_grid(walk, ai).cells
