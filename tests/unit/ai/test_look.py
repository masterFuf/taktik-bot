"""The look: a model that sees a picture of several items rates each one, and only the items it was sent.

The engine reads the items on the screen and frames the picture (`ai/look_framing.py`); the model says,
for each item by its place in the picture, what it shows, how sensitive it is and whether it is relevant.
It never places an item: a place it names that was not sent is rejected, an item it leaves out stays
unrated. It fails closed: no measured model, no picture, a failed call or nothing readable give no rating.

The bounds below are those of the grid cells of a real capture (Instagram 410 in French on a Pixel 3a,
1080x2220, `ig410_fr_profile_grid_prescroll_b_header_folded.xml`): cells of 358x477 px, 3 px apart.
The models are faked: no call leaves the machine.
"""

from __future__ import annotations

import json

import pytest

from taktik.core.ai import openrouter_policy as policy
from taktik.core.ai.look import (
    ITEMS_PROFILE_POSTS,
    SENSITIVITY_ADULT,
    SENSITIVITY_DOUBT,
    SENSITIVITY_NONE,
    PictureToLook,
    Place,
    read_look,
)
from taktik.core.ai.look_framing import LOOK_MIN_ITEM_EDGE_PX, ItemOnScreen, frame_items
from taktik.core.ai.providers.openrouter import VISION_IMAGE_MAX_EDGE, AIService
from taktik.core.ai.seeing import (
    UNAVAILABLE_FAILED,
    UNAVAILABLE_NO_IMAGE,
    UNAVAILABLE_UNMEASURED,
    UNAVAILABLE_UNREADABLE,
)
from taktik.core.ai.spend import AI_SPEND_POST
from unit.ai_comment_models import FakeModels

# The grid of the capture: rows at these tops, columns at these lefts, 358x477 a cell.
ROW_TOPS = (366, 846, 1326)
COLUMN_LEFTS = (0, 361, 722)
CELL_W, CELL_H = 358, 477


def grid_cells(rows: int, columns: int = 3, first_row: int = 1):
    return [ItemOnScreen(Place(first_row + r, c + 1),
                         (COLUMN_LEFTS[c], ROW_TOPS[r], COLUMN_LEFTS[c] + CELL_W, ROW_TOPS[r] + CELL_H))
            for r in range(rows) for c in range(columns)]


SIX = tuple(Place(row, column) for row in (1, 2) for column in (1, 2, 3))


def answer(*items):
    return json.dumps({"items": [dict(zip(("row", "column", "shows", "sensitivity", "relevant"), item))
                                 for item in items]})


# ------------------------------------------------------------------------------------------- the framing

def test_three_rows_of_a_1080_wide_grid_fit_at_about_191_px_a_cell():
    framing = frame_items(grid_cells(3))

    assert framing.rows_sent == 3
    assert framing.crop_box == (0, 366, 1080, 1803)
    assert max(framing.size) == VISION_IMAGE_MAX_EDGE
    assert framing.size == (577, 768)
    assert framing.item_edge_px == 191 >= LOOK_MIN_ITEM_EDGE_PX
    assert framing.places == tuple(Place(row, column) for row in (1, 2, 3) for column in (1, 2, 3))


def test_a_fourth_row_would_shrink_the_cells_under_the_floor_and_stays_out():
    """Four rows of the same grid would send cells of about 144 px: the picture keeps three."""
    four = grid_cells(3) + [ItemOnScreen(Place(4, c + 1), (COLUMN_LEFTS[c], 1806, COLUMN_LEFTS[c] + CELL_W, 2283))
                            for c in range(3)]

    framing = frame_items(four)

    assert (framing.rows_full, framing.rows_sent, framing.room_for_more) == (4, 3, False)


def test_fewer_rows_than_the_picture_holds_leave_room_for_more():
    framing = frame_items(grid_cells(2))

    assert framing.rows_sent == 2 and framing.item_edge_px == 254
    assert framing.room_for_more is True
    assert frame_items(grid_cells(3)).room_for_more is False


def test_a_higher_floor_keeps_fewer_rows():
    assert frame_items(grid_cells(3), min_item_edge=200).rows_sent == 2


def test_the_rows_after_a_scroll_are_numbered_in_the_picture_and_mapped_to_the_grid():
    framing = frame_items(grid_cells(2, first_row=5))

    assert framing.places[0] == Place(1, 1)
    assert framing.on_screen[Place(1, 1)] == Place(5, 1)
    assert framing.on_screen[Place(2, 3)] == Place(6, 3)


def test_a_short_last_row_keeps_its_columns():
    three_and_one = grid_cells(1) + [ItemOnScreen(Place(2, 1), (0, 846, 358, 1323))]

    framing = frame_items(three_and_one)

    assert framing.places == (Place(1, 1), Place(1, 2), Place(1, 3), Place(2, 1))


def test_no_item_is_no_picture():
    assert frame_items([]) is None


# ------------------------------------------------------------------------------------------- the reading

def test_each_item_sent_is_read_by_its_place():
    look = read_look(answer((1, 1, "Une coupe au carré", "none", True), (1, 2, "Un plat de pâtes", "none", False),
                            (1, 3, "Une femme en maillot", "doubt", False), (2, 1, "Nu dans une baignoire",
                                                                              "adult", False),
                            (2, 2, "Un salon", "none", True), (2, 3, "Un logo", "none", True)), SIX)

    assert look.available and look.unrated == ()
    assert look.item_at(Place(1, 1)).shows == "Une coupe au carré"
    assert look.item_at(Place(1, 3)).sensitivity == SENSITIVITY_DOUBT and look.item_at(Place(1, 3)).excluded
    assert look.item_at(Place(2, 2)).excluded is False
    assert look.leave_profile is True and look.comment_forbidden is True


def test_a_place_the_engine_did_not_send_is_rejected_never_kept():
    look = read_look(answer((1, 1, "Une coupe", "none", True), (3, 1, "Une case inventée", "none", True),
                            (1, 4, "Hors grille", "none", True)), SIX)

    assert [item.place for item in look.items] == [Place(1, 1)]
    assert len(look.rejected) == 2


def test_an_item_the_model_left_out_stays_unrated():
    look = read_look(answer((1, 1, "Une coupe", "none", True), (2, 3, "Un logo", "none", True)), SIX)

    assert look.available
    assert look.unrated == (Place(1, 2), Place(1, 3), Place(2, 1), Place(2, 2))
    assert look.item_at(Place(1, 2)) is None


def test_a_place_named_twice_keeps_the_first_rating():
    look = read_look(answer((1, 1, "Une coupe", "none", True), (1, 1, "Autre chose", "adult", False)), SIX)

    assert look.item_at(Place(1, 1)).shows == "Une coupe"
    assert len(look.rejected) == 1


def test_an_unknown_sensitivity_is_doubt_and_a_missing_relevance_is_not_said():
    look = read_look(answer((1, 1, "Une plage", "spicy", "yes")), SIX)

    item = look.item_at(Place(1, 1))
    assert item.sensitivity == SENSITIVITY_DOUBT
    assert item.relevant is None


def test_rows_and_columns_written_as_digits_are_read():
    look = read_look('{"items": [{"row": "2", "column": "3", "shows": "Un logo", "sensitivity": "none", '
                     '"relevant": true}]}', SIX)

    assert look.item_at(Place(2, 3)).sensitivity == SENSITIVITY_NONE


@pytest.mark.parametrize("raw", [
    "",
    "The grid shows six haircuts.",
    '{"items": "six haircuts"}',
    '{"items": []}',
    '{"items": [{"row": 9, "column": 9, "shows": "x", "sensitivity": "none", "relevant": true}]}',
])
def test_an_answer_that_rates_nothing_sent_is_no_rating(raw):
    look = read_look(raw, SIX)

    assert look.available is False and look.unavailable == UNAVAILABLE_UNREADABLE
    assert look.items == () and look.unrated == SIX
    assert look.leave_profile is False and look.comment_forbidden is False


# ------------------------------------------------------------------------------------------- the call

def looking_service(reply, provider: str = "openrouter"):
    key = "sk-ant-api03-" + "k" * 40 if provider == "anthropic" else "test-key"
    ai = AIService(api_key=key, provider=provider)
    models = FakeModels({policy.MODEL_LOOK: reply})
    ai.vision_completion = models
    return ai, models


PICTURE = PictureToLook("grid.png", SIX, ITEMS_PROFILE_POSTS, author="someone")


def test_the_look_asks_its_measured_model_once_and_keeps_cost_and_model():
    ai, models = looking_service(answer((1, 1, "Une coupe au carré", "none", True)))

    look = ai.look_at(PICTURE, account_persona={"niche": "coiffure"}, app_language="fr")

    assert len(models.calls) == 1
    call = models.calls[0]
    assert (call["model"], call["temperature"], call["max_tokens"], call["kind"]) == (
        policy.MODEL_LOOK, policy.LOOK_TEMPERATURE, policy.LOOK_MAX_TOKENS, AI_SPEND_POST)
    assert call["image"] == "grid.png"
    assert "Niche: coiffure" in call["user"] and "French" in call["user"]
    assert "- row 1: columns 1, 2, 3" in call["user"] and "- row 2: columns 1, 2, 3" in call["user"]
    assert '"adult"' in call["user"] and "Swimwear at the beach" in call["user"]
    assert look.model == policy.MODEL_LOOK and look.cost_usd == pytest.approx(0.001)
    assert look.duration_ms is not None


def test_the_look_model_is_pinned_to_the_backends_it_was_measured_on():
    assert policy.MODEL_LOOK in policy.PROVIDER_PREFERENCE_BY_MODEL
    assert policy.TASK_LOOK in policy.MEASURED_MODEL_REQUIRED_TASKS
    assert not policy.FALLBACK_MODELS_BY_TASK.get(policy.TASK_LOOK)


def test_a_provider_whose_look_model_was_not_measured_pays_nothing():
    ai, models = looking_service(answer((1, 1, "x", "none", True)), provider="anthropic")

    look = ai.look_at(PICTURE)

    assert models.calls == []
    assert look.unavailable == UNAVAILABLE_UNMEASURED and look.unrated == SIX


def test_no_picture_is_no_call():
    ai, models = looking_service(answer((1, 1, "x", "none", True)))

    look = ai.look_at(PictureToLook(None, SIX, ITEMS_PROFILE_POSTS))

    assert models.calls == [] and look.unavailable == UNAVAILABLE_NO_IMAGE


def test_a_failed_call_is_no_rating_with_its_error():
    ai, _models = looking_service({"success": False, "error": "timeout after 45 s", "cost_usd": None})

    look = ai.look_at(PICTURE)

    assert look.unavailable == UNAVAILABLE_FAILED and "timeout" in look.reason
    assert look.items == ()


def test_the_comment_models_stay_measured_on_their_own_tasks():
    ai, _models = looking_service(answer((1, 1, "x", "none", True)))
    assert ai.comment_models_measured is True and ai.look_model_measured is True
    assert policy.COMMENT_TASKS == (policy.TASK_COMMENT_DECISION, policy.TASK_COMMENT_WRITING)
    assert set(policy.COMMENT_TASKS) < set(policy.MEASURED_MODEL_REQUIRED_TASKS)


def test_sensitivities_say_adult_with_the_word_of_the_comment_lock():
    from taktik.core.ai.comments.double_lock import REFUSAL_ADULT

    assert SENSITIVITY_ADULT == REFUSAL_ADULT
