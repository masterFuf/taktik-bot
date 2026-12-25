"""Instagram information windows: acknowledged or closed, never answered.

Instagram announces a feature in a window laid over the screen. Two shapes are known, both read on
real dumps of IG 410.0.0.53.71:

- the promo dialog: an image, a headline, a body, a primary action and sometimes a secondary one.
  On the story editor (English), "Your stories can now reach more people" covered the "Your story"
  button and the publish stopped on `share_not_found`. It is closed through its primary action,
  only when that action acknowledges ("OK"): an acknowledgement changes no setting. The secondary
  action ("View settings") is never tapped.
- the promotional sheet: a bottom sheet with one action. On the video editor, "Level up your videos
  with Edits" offers "Get App", drawn exactly over the editor's Next, which stays in the tree: the
  tap meant for Next opened the Play Store and the publish stopped on `composer_not_reached`. It is
  closed by the area above it; its action is never tapped.

A window whose way out is not known is left on screen and reported: the `igds_*` ids are a generic
chassis, and a button that accepts something must not be pressed on the strength of its ids.
"""

import random
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

from loguru import logger

from taktik.core.shared.device.facade import as_device_facade

from taktik.core.social_media.instagram.actions.base.device.facade import DeviceFacade
from taktik.core.social_media.instagram.ui.selectors.shell.popups import POPUP_SELECTORS

# A window that follows another one comes up quickly, if at all.
_NEXT_WINDOW_WAIT_S = 1.5


@dataclass(frozen=True)
class InformationWindows:
    """What `acknowledge_information_windows` did."""

    # Windows closed, by their acknowledgement or by the area above the sheet.
    acknowledged: int = 0
    # Headline of a window left on screen (no known way out, or the tap did not close it).
    left_on_screen: str = ""

    @property
    def ok(self) -> bool:
        return not self.left_on_screen


@dataclass(frozen=True)
class _Window:
    """A window read on one photo of the screen."""

    headline: str
    # The element that closes it without accepting anything; None when it shows none.
    way_out: Optional[Any]
    # How it closes, for the logs.
    closing: str


def acknowledge_information_windows(
    device,
    *,
    unless_on_screen: Sequence[str] = (),
    wait_s: float = 6.0,
    settle_s: float = 3.0,
    max_windows: int = 2,
    log: Optional[Callable[[str, str], None]] = None,
) -> InformationWindows:
    """Close the information windows on screen without accepting what they offer.

    Waits up to `wait_s` for a window; stops waiting as soon as `unless_on_screen` shows (what the
    caller is after), and touches nothing then. At most `max_windows` taps.
    `device`: the Instagram device facade, or a uiautomator2 device (wrapped in it).
    """
    facade = as_device_facade(device, DeviceFacade)
    say = log or _log_to_logger
    wanted = [unless_on_screen] if isinstance(unless_on_screen, str) else list(unless_on_screen)
    acknowledged = 0
    still_there = ""
    for _ in range(max_windows):
        photo = facade.wait_for_snapshot(
            lambda p: _window_on(p) is not None or bool(wanted and p.exists(wanted)),
            wait_s,
        )
        window = _window_on(photo) if photo is not None else None
        if window is None:
            return InformationWindows(acknowledged)
        if window.way_out is None or not window.way_out.bounds:
            say("warning", f"Information window left on screen, no known way out: {window.headline}")
            return InformationWindows(acknowledged, window.headline)
        _reading_pause()
        if not facade.human_tap(window.way_out.bounds):
            return InformationWindows(acknowledged, window.headline)
        facade.invalidate_snapshot()
        headline = window.headline
        if facade.wait_for_snapshot(lambda p: not _shows(p, headline), settle_s) is None:
            still_there = headline
            say("warning", f"Information window still on screen after the tap: {still_there}")
        else:
            still_there = ""
            acknowledged += 1
            say("info", f"Information window {window.closing}: {window.headline}")
        wait_s = _NEXT_WINDOW_WAIT_S
    return InformationWindows(acknowledged, still_there)


def _window_on(photo) -> Optional[_Window]:
    """The information window on this photo of the screen, None when it shows none."""
    sel = POPUP_SELECTORS
    if photo.exists(sel.information_window):
        return _Window(headline=_text_of(photo, sel.information_window_headline),
                       way_out=photo.first(sel.information_window_acknowledgement),
                       closing="acknowledged (OK)")
    if photo.exists(sel.promo_sheet):
        return _Window(headline=_text_of(photo, sel.promo_sheet_headline),
                       way_out=photo.first(sel.promo_sheet_close),
                       closing="closed without its action")
    return None


def _shows(photo, headline: str) -> bool:
    window = _window_on(photo)
    return window is not None and window.headline == headline


def _text_of(photo, selector: str) -> str:
    node = photo.first(selector)
    return (node.text if node is not None else "") or "untitled"


def _reading_pause() -> None:
    # A person reads the window before closing it.
    time.sleep(random.uniform(0.6, 1.5))


def _log_to_logger(level: str, message: str) -> None:
    getattr(logger, level, logger.info)(f"[InformationWindow] {message}")
