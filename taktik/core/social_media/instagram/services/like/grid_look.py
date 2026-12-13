"""The look at a profile's posts grid: the posts on screen, rated in one call by a model that sees them.

On a profile, before the walk of its posts chooses which to open: the grid shown (`show_profile_posts_grid`),
its thumbnails read in the tree with their row, column and bounds (`posts_grid_cells`), the picture framed
on the rows fully on screen (`ai/look_framing.py`), cut from a screenshot of the same screen, and the look
asked (`AIService.look_at`, `ai/look.py`). The answer comes back by the grid's own positions, read in the
tree: the model never places a post.

When the screen shows fewer full rows than the picture can hold (the grid still under the profile's
header), the grid is moved once by the walk's own humanised scroll, the one that reveals the grid before
an entry (`PostNavigationMixin._session_grid_scroll`), and read again. No other gesture: no tap, no like.

Nothing is retained here: the caller chooses from the ratings. A grid not shown, no full row, a screenshot
that fails or a screen that moves while it is taken give a look with no rating, said with its reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Protocol, Tuple

from loguru import logger

from taktik.core.ai.look import ITEMS_PROFILE_POSTS, Look, PictureToLook, Place, no_look
from taktik.core.ai.look_framing import Framing, ItemOnScreen, frame_items
from taktik.core.ai.seeing import UNAVAILABLE_NO_IMAGE
from taktik.core.shared.device.snapshot import ScreenSnapshot, SnapshotUnavailable
from taktik.core.shared.vision.capture import ai_picture_path, capture_non_blank, framed_picture
from taktik.core.social_media.instagram.actions.atomic.navigation.profile_grid import (
    GridCell,
    posts_grid_cells,
    show_profile_posts_grid,
)

# The walk's scroll that reveals the grid, as the entry into a profile's posts makes it: a controlled
# swipe of this share of the screen's height (`PostNavigationMixin._visible_grid_thumbnails`).
REVEAL_CONTEXT = "profile_grid_reveal"
REVEAL_DISTANCE_RATIO = 0.30


class GridWalk(Protocol):
    """What the look needs of the walk of a profile's posts (`LikeOrchestration`): its device, and its
    humanised scroll of the grid."""

    device: Any

    def _session_grid_scroll(self, context: str, distance_ratio: float, coast: bool = False) -> bool: ...


@dataclass(frozen=True)
class GridLook:
    """The look at the grid, with the grid's cells it was about.

    look          the ratings, by place in the picture (`Look`)
    cells         for each place in the picture, the grid cell it is (row, column, position on the profile)
    framing       the picture sent: its cut, its size, the rows it holds; None when none was sent
    picture_path  the picture sent, kept for the run; None when none was sent
    scrolled      the grid was moved once before the look
    """

    look: Look
    cells: Dict[Place, GridCell]
    framing: Optional[Framing] = None
    picture_path: Optional[str] = None
    scrolled: bool = False

    def details(self) -> Dict[str, Any]:
        """The look as plain data (the Lab's `details`): each cell sent by its grid position, rated or not."""
        look, framing = self.look, self.framing
        cells = []
        for place in look.places:
            cell, item = self.cells.get(place), look.item_at(place)
            cells.append({
                "position": cell.position if cell else None,
                "row": cell.row if cell else None,
                "column": cell.column if cell else None,
                "rated": item is not None,
                "shows": item.shows if item else None,
                "sensitivity": item.sensitivity if item else None,
                "relevant": item.relevant if item else None,
            })
        return {
            "available": look.available,
            "unavailable": look.unavailable,
            "reason": look.reason,
            "model": look.model,
            "cost_usd": look.cost_usd,
            "duration_ms": look.duration_ms,
            "scrolled": self.scrolled,
            "rows_full": framing.rows_full if framing else 0,
            "rows_sent": framing.rows_sent if framing else 0,
            "item_edge_px": framing.item_edge_px if framing else None,
            "picture_size": list(framing.size) if framing else None,
            "cells": cells,
            "rejected": list(look.rejected),
            "leave_profile": look.leave_profile,
            "comment_forbidden": look.comment_forbidden,
        }


def look_at_profile_grid(walk: GridWalk, ai: Any, *, account_persona: Optional[dict] = None,
                         app_language: str = "en", author: str = "") -> GridLook:
    """Rate the posts of the profile on screen, by their grid position. `ai` is the run's AI service
    (`AIService`), `account_persona` the account that looks, `author` the profile's handle (log and
    picture name). Be on a profile."""
    device = walk.device
    grid = show_profile_posts_grid(device)
    if not grid.shown or grid.photo is None:
        return _unavailable("the posts grid is not on screen")

    photo, scrolled = grid.photo, False
    framing = _framing_of(photo)
    if _worth_a_scroll(posts_grid_cells(photo), framing):
        scrolled = bool(walk._session_grid_scroll(REVEAL_CONTEXT, distance_ratio=REVEAL_DISTANCE_RATIO))
        if scrolled:
            photo = _photo_of(device)
            framing = _framing_of(photo) if photo is not None else None
    if framing is None or photo is None:
        return _unavailable("no row of the grid fully on screen", scrolled=scrolled)

    captured = _screenshot_of_the_same_screen(device, photo)
    if captured is None:
        return _unavailable("no screenshot of the grid as the tree shows it", framing=framing, scrolled=scrolled)
    screenshot, screen_size = captured
    path = ai_picture_path(f"grid_{author or 'unknown'}.png")
    framed_picture(screenshot, _on_the_screenshot(framing.crop_box, screen_size, screenshot.size),
                   framing.size).save(path, format="PNG")

    by_row_column = {(cell.row, cell.column): cell for cell in posts_grid_cells(photo)}
    cells = {place: by_row_column[(on_screen.row, on_screen.column)]
             for place, on_screen in framing.on_screen.items()}
    logger.info(f"[look] @{author or '?'}: grid positions {sorted(cell.position for cell in cells.values())} "
                f"sent at {framing.item_edge_px} px a cell ({framing.size[0]}x{framing.size[1]})")
    look = ai.look_at(PictureToLook(path, framing.places, ITEMS_PROFILE_POSTS, author=author),
                      account_persona=account_persona, app_language=app_language)
    return GridLook(look=look, cells=cells, framing=framing, picture_path=path, scrolled=scrolled)


def _unavailable(reason: str, *, framing: Optional[Framing] = None, scrolled: bool = False) -> GridLook:
    logger.info(f"[look] no look at the grid: {reason}")
    return GridLook(look=no_look(UNAVAILABLE_NO_IMAGE, reason), cells={}, framing=framing, scrolled=scrolled)


def _framing_of(photo: ScreenSnapshot) -> Optional[Framing]:
    """The picture of the rows fully on screen, by the cells' grid row and column."""
    items = [ItemOnScreen(Place(cell.row, cell.column), cell.bounds)
             for cell in posts_grid_cells(photo) if cell.fully_shown]
    return frame_items(items)


def _worth_a_scroll(cells: Tuple[GridCell, ...], framing: Optional[Framing]) -> bool:
    """Whether moving the grid once may show more of it in the picture: thumbnails are on screen, and
    either none is whole, or the picture has room for a row that sits, cut, under the last whole one."""
    if not cells:
        return False
    if framing is None:
        return True
    last_full_row = max(cell.row for cell in cells if cell.fully_shown)
    return framing.room_for_more and any(not cell.fully_shown and cell.row > last_full_row for cell in cells)


def _photo_of(device) -> Optional[ScreenSnapshot]:
    device.invalidate_snapshot()
    try:
        return device.snapshot()
    except SnapshotUnavailable as exc:
        logger.warning(f"[look] the grid could not be read again after the scroll: {exc}")
        return None


def _screenshot_of_the_same_screen(device, photo: ScreenSnapshot):
    """A screenshot taken while the grid shows what `photo` read, with the screen's size; None when the
    capture fails or comes back black, or when the grid moved between the tree and the picture (read again
    after the capture, twice at most)."""
    expected = _full_cells(photo)
    for _attempt in range(2):
        image = capture_non_blank(device.device)
        if image is None:
            logger.warning("[look] the screenshot of the grid failed or came back black")
            return None
        after = _photo_of(device)
        if after is not None and _full_cells(after) == expected:
            return image, device.get_screen_size()
        logger.info("[look] the grid moved while it was captured: captured again")
        expected = _full_cells(after) if after is not None else expected
    logger.warning("[look] the grid kept moving: no picture of it")
    return None


def _full_cells(photo: ScreenSnapshot) -> Tuple[Tuple[int, Tuple[int, int, int, int]], ...]:
    return tuple((cell.position, cell.bounds) for cell in posts_grid_cells(photo) if cell.fully_shown)


def _on_the_screenshot(box: Tuple[int, int, int, int], screen_size: Tuple[int, int],
                       image_size: Tuple[int, int]) -> Tuple[int, int, int, int]:
    """`box`, read in the tree's pixels, in the screenshot's: the same unless the phone returns its
    screenshot at another size than its screen."""
    scale_x = image_size[0] / screen_size[0] if screen_size[0] else 1.0
    scale_y = image_size[1] / screen_size[1] if screen_size[1] else 1.0
    left, top, right, bottom = box
    return (round(left * scale_x), round(top * scale_y), round(right * scale_x), round(bottom * scale_y))


__all__ = ["GridLook", "GridWalk", "REVEAL_CONTEXT", "REVEAL_DISTANCE_RATIO", "look_at_profile_grid"]
