"""How the look frames its picture: which items go in it, where it is cut, how big it is sent.

The engine reads the items on the screen (their place in their layout and their bounds); this module,
pure arithmetic, decides the picture: the rows of items fully on screen, from the top, as many as fit
while each item keeps `LOOK_MIN_ITEM_EDGE_PX` on its shorter edge once the picture is brought to the
size the provider sends (`VISION_IMAGE_MAX_EDGE` on its longer edge, `providers/openrouter.py`). The
number of rows therefore follows the real size of the items against the width of the rows: no pixel is
written here, every length comes from the bounds read on the phone.

The picture is cut on the union of the rows kept and scaled to exactly that size, up or down (Lanczos,
nothing invented): the provider then sends it as it is. The bench of 2026-12-13 read 85.6 % of the cells
right at about 120 px a cell and 95.5 % at about 256 px, the same pictures enlarged twice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .look import Place
from .providers.openrouter import VISION_IMAGE_MAX_EDGE

Bounds = Tuple[int, int, int, int]

# The smallest edge an item keeps in the picture sent. Between the two points the bench measured (85.6 % of
# cells read right at about 120 px, 95.5 % at about 256 px); on a 1080-wide grid of 3:4 cells, three rows
# send cells of about 191 px, four rows about 144 px.
LOOK_MIN_ITEM_EDGE_PX = 190


@dataclass(frozen=True)
class ItemOnScreen:
    """An item fully on screen: its place in its layout on screen (a grid's row and column), its bounds."""

    place: Place
    bounds: Bounds


@dataclass(frozen=True)
class Framing:
    """The picture the look sends.

    crop_box        what is cut from the screenshot (left, top, right, bottom), in screen pixels
    size            the size the cut is scaled to (width, height): the picture sent
    places          the items in the picture, by their place IN THE PICTURE (row 1 = its top row)
    on_screen       for each place in the picture, the item's place on screen
    item_edge_px    the shortest edge of an item in the picture sent
    rows_full       the rows of items fully on screen
    rows_sent       the rows in the picture: the first `rows_sent` of `rows_full`
    room_for_more   one more full row would still fit: the screen shows fewer rows than the picture can hold
    """

    crop_box: Bounds
    size: Tuple[int, int]
    places: Tuple[Place, ...]
    on_screen: Dict[Place, Place]
    item_edge_px: int
    rows_full: int
    rows_sent: int
    room_for_more: bool


def _union(bounds: Sequence[Bounds]) -> Bounds:
    return (min(b[0] for b in bounds), min(b[1] for b in bounds),
            max(b[2] for b in bounds), max(b[3] for b in bounds))


def _scaled_edge(rows: Sequence[Sequence[ItemOnScreen]], max_edge: int) -> Tuple[Bounds, float, int]:
    """The union of `rows`, the scale that brings its longer edge to `max_edge`, and the shortest item
    edge at that scale."""
    box = _union([item.bounds for row in rows for item in row])
    longer = max(box[2] - box[0], box[3] - box[1])
    scale = max_edge / longer
    shortest = min(min(item.bounds[2] - item.bounds[0], item.bounds[3] - item.bounds[1])
                   for row in rows for item in row)
    return box, scale, int(shortest * scale)


def frame_items(items: Sequence[ItemOnScreen], *, max_edge: int = VISION_IMAGE_MAX_EDGE,
                min_item_edge: int = LOOK_MIN_ITEM_EDGE_PX) -> Optional[Framing]:
    """The picture of the first rows of `items` (all fully on screen) that fit; None without an item,
    or when even one row would leave an item under `min_item_edge`.

    Rows are taken from the top, in the order of the screen, and stop at the first row that would make
    an item too small. `room_for_more` says whether a row one pitch further down (the distance between
    two rows on screen, or one row's height when a single row shows) would still fit.
    """
    if not items:
        return None
    by_row: Dict[int, List[ItemOnScreen]] = {}
    for item in items:
        by_row.setdefault(item.place.row, []).append(item)
    rows = [sorted(by_row[row], key=lambda item: item.place.column) for row in sorted(by_row)]

    kept = 0
    for count in range(1, len(rows) + 1):
        _box, _scale, edge = _scaled_edge(rows[:count], max_edge)
        if edge < min_item_edge:
            break
        kept = count
    if kept == 0:
        return None

    sent = rows[:kept]
    box, scale, edge = _scaled_edge(sent, max_edge)
    size = (max(1, min(max_edge, round((box[2] - box[0]) * scale))),
            max(1, min(max_edge, round((box[3] - box[1]) * scale))))
    # A column keeps its rank across the picture: a short last row stays under the first columns.
    first_column = min(item.place.column for row in sent for item in row)
    places: List[Place] = []
    on_screen: Dict[Place, Place] = {}
    for row_in_picture, row in enumerate(sent, start=1):
        for item in row:
            place = Place(row_in_picture, item.place.column - first_column + 1)
            places.append(place)
            on_screen[place] = item.place
    return Framing(crop_box=box, size=size, places=tuple(places), on_screen=on_screen, item_edge_px=edge,
                   rows_full=len(rows), rows_sent=kept,
                   room_for_more=kept == len(rows) and _one_more_row_fits(sent, max_edge, min_item_edge))


def _one_more_row_fits(rows: Sequence[Sequence[ItemOnScreen]], max_edge: int, min_item_edge: int) -> bool:
    """Whether the picture could hold one more row like the last one, a pitch further down."""
    last = rows[-1]
    top_of_last = min(item.bounds[1] for item in last)
    if len(rows) > 1:
        pitch = top_of_last - min(item.bounds[1] for item in rows[-2])
    else:
        pitch = max(item.bounds[3] for item in last) - top_of_last
    one_more = [ItemOnScreen(item.place, (item.bounds[0], item.bounds[1] + pitch, item.bounds[2],
                                          item.bounds[3] + pitch)) for item in last]
    _box, _scale, edge = _scaled_edge([*rows, one_more], max_edge)
    return edge >= min_item_edge


__all__ = ["Framing", "ItemOnScreen", "LOOK_MIN_ITEM_EDGE_PX", "frame_items"]
