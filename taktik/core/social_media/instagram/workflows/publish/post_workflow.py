"""
Instagram POST publish workflow.
=================================
Publish a single photo or video as a feed POST, from a local file.

The flow reproduces, step by step, the sequence validated through the diagnostics
(selector-only, with NO hardcoded coordinate):

  1. push the file and index it in the media store
  2. launch the app, clone-aware, match the selectors to it (its installed version, its package, the
     app language), and come back to the feed; restart the app when it does not get there
  3. open the creation screen; when it opens the camera (story), answer Android's camera and
     microphone prompts "Only this time", never a lasting grant
  4. close the draft modal when present, optional
  5. select the first media of the gallery, the most recent being the pushed one, and take it out of
     the square Instagram crops it to; a carousel selects each of its pages, and goes on only when
     the screen shows them all, numbered in the caller's order
  6. tap next until the composer screen, recognised by its caption field; a promotional sheet laid
     over the video editor is closed first, its action never tapped
  7. type the caption and the hashtags
  8. Tape "Share".
  9. wait for the composer to close, Instagram still on screen, which commits the share
 10. wait for Instagram to finish uploading; once that is seen on screen, delete the pushed media

The story has its own tail: the editor's "Your story" button, reached past Instagram's information
windows (a promo dialog closed with its "OK", never its settings action), then our own bubble of the
feed tray, read before and after the share.

Every selector comes from
`taktik/core/social_media/instagram/ui/selectors/surfaces/content_creation.py`.
The publish bridge is only an adapter
(connexion device -> ce workflow -> evenements JSON).
"""

from __future__ import annotations

import os
import random
import time
from typing import Callable, Dict, List, Optional

from loguru import logger

from taktik.core.clone import get_active_package
from taktik.core.database.account_health import witness_for
from taktik.core.shared.behavior.gesture_primitives import human_drag_between_raw
from taktik.core.shared.diagnostics import run_halt
from taktik.core.shared.diagnostics.action_block import look_for_action_block
from taktik.core.shared.diagnostics.foreground_guard import paquet_etranger
from taktik.core.shared.diagnostics.screen_snapshot import capture_screen_snapshot
from taktik.core.shared.device.media_store import (
    delete_pushed_media,
    purge_pushed_media,
    push_media,
    scan_wait_for,
    trigger_media_scan,
)
from taktik.core.shared.device.permissions import allow_prompts_this_time_only
from taktik.core.social_media.instagram.actions.atomic.interaction.information_window import (
    InformationWindows,
    acknowledge_information_windows,
)
from taktik.core.social_media.instagram.ui.selectors.shell.popups import POPUP_SELECTORS
from taktik.core.social_media.instagram.ui.selectors.surfaces.content_creation import (
    CONTENT_CREATION_SELECTORS as CC,
)

# How long a window is given to come up over the screen that Next is about to leave.
_EDITOR_WINDOW_WAIT_S = 3.0

# How long an upload Instagram still shows is waited for: 21 MB took seven minutes on a weak mobile
# network, and leaving before the end hands the phone to a run that restarts Instagram under it.
UPLOAD_LONGEST_S = 1800.0


# ---------------------------------------------------------------------------
# IPC fallbacks
# ---------------------------------------------------------------------------

def _default_log(level: str, message: str) -> None:
    getattr(logger, level if hasattr(logger, level) else "info")(message)


def _default_status(status: str, message: str = "") -> None:
    logger.info(f"[{status}] {message}")


class InstagramPostWorkflow:
    """Publie un media unique en POST de feed Instagram.

    Parameters
    ----------
    device       : objet device uiautomator2 (ConnectionService.device)
    device_id    : serial ADB
    log          : callback (level, message), emitted to the debug console
    status       : callback (status, message) -> mise a jour d'etat
    package_name : package Instagram (clone) cible ; defaut = package actif
    installed_version : the installed version of that Instagram, read when the selectors are matched
                   to it (`InstagramRunPhone.installed_version`); None: the host matched them already
    """

    def __init__(
        self,
        device,
        device_id: str,
        *,
        log: Optional[Callable[[str, str], None]] = None,
        status: Optional[Callable[[str, str], None]] = None,
        package_name: Optional[str] = None,
        post_type: str = "post",
        story_via_feed: bool = False,
        account_username: Optional[str] = None,
        installed_version: Optional[Callable[[], Optional[str]]] = None,
    ):
        self.device = device
        self._installed_version = installed_version
        # The operated account: a refused publication is filed in its health history.
        self.account_username = (account_username or "").strip().lstrip("@") or None
        self.device_id = device_id
        self._log = log or _default_log
        self._status = status or _default_status
        self.package_name = package_name or get_active_package()
        # post | reel | carousel | story. post and reel share the same composer flow
        # (a video auto-routes to the reel composer); carousel adds multi-select; story
        # uses a distinct tail (no Next/caption screen, "Your story" button).
        self.post_type = (post_type or "post").lower()
        # Story entry method: False = create "+" then STORY tab; True = tap our own
        # bubble in the feed reels tray ("Add to story"). Both reach the same gallery.
        self.story_via_feed = bool(story_via_feed)
        # Android permission prompts answered "Only this time" during this run.
        self.permission_prompts_answered = 0
        # Instagram information windows closed with their acknowledgement during this run.
        self.information_windows_acknowledged = 0
        # Device paths of the media this run pushed, deleted once the publish is confirmed.
        self._pushed_paths: List[str] = []
        self._a = self._build_actions(device)

    # ------------------------------------------------------------------
    # Action bundle (same atomic facades the Cartography Lab validated with)
    # ------------------------------------------------------------------

    @staticmethod
    def _build_actions(device) -> dict:
        from taktik.core.social_media.instagram.actions.atomic.interaction import ClickActions
        from taktik.core.social_media.instagram.actions.atomic.navigation import NavigationActions
        from taktik.core.social_media.instagram.actions.atomic.text import TextActions
        from taktik.core.social_media.instagram.actions.base.device.facade import DeviceFacade

        facade = DeviceFacade(device)
        return {
            "click": ClickActions(facade),
            "nav": NavigationActions(facade),
            "kb": TextActions(facade),
        }

    # ------------------------------------------------------------------
    # Public entrypoint
    # ------------------------------------------------------------------

    def execute(
        self,
        caption: str = "",
        hashtags: Optional[List[str]] = None,
        media_paths: Optional[List[str]] = None,
        stop_before_share: bool = False,
    ) -> dict:
        """Publie `media_paths` selon `post_type` (post/reel/carousel/story).

        `stop_before_share` runs the whole flow but stops on the last screen without tapping the
        share button, so the diagnostic bench can measure the navigation end to end without
        posting anything publicly. It is a flag on the production path on purpose: a bench that
        reimplements the flow to avoid the last tap would no longer be testing this workflow.

        Returns dict {success: bool, message: str, error_type: str | None, confirmed: bool}.
        `confirmed` is True only when the screen showed the upload finished; only then are the
        pushed media deleted from the phone (`media_released`).
        """
        hashtags = hashtags or []
        media_paths = [p for p in (media_paths or []) if p]
        # A refused publication becomes one entry of the account's health history, as in every run.
        run_halt.configurer_temoin(witness_for(
            "instagram", lambda: self.account_username, source_type=lambda: "PUBLISH"))

        if not media_paths:
            return self._error("no_media", "At least one media path is required")
        for path in media_paths:
            if not os.path.isfile(path):
                return self._error("file_not_found", f"File not found: {path}")

        # 1. Push every media (MediaStore keeps the most recent at the top of the grid)
        if not self._push_all(media_paths):
            return self._error("push_failed", "Failed to push media to device")

        # 2. Launch Instagram, match the selectors to it, return to the feed
        self._launch_and_home()

        # Story has a distinct tail (no Next/caption screen).
        if self.post_type == "story":
            return self._release_media_if_confirmed(self._publish_story(stop_before_share))

        # 3. Open creation + ensure the gallery grid is visible
        err = self._open_creation_and_gallery()
        if err:
            return err

        # 4. Select media (carousel = multi-select N, else the first thumbnail)
        self._status("selecting", "Selecting media from gallery...")
        if self.post_type == "carousel":
            if not self._select_carousel(len(media_paths)):
                return self._error("gallery_item_not_found",
                                   f"Could not select the {len(media_paths)} media of the carousel in their order")
        else:
            if not self._tap(CC.first_gallery_item_xpath(), timeout=6):
                return self._error("gallery_item_not_found", "Could not select media from gallery")
            time.sleep(1.0)
            if self.post_type == "post":
                self._show_media_whole()

        # 5. Compose (Next-loop -> caption) and share
        return self._release_media_if_confirmed(self._compose_and_share(caption, hashtags, stop_before_share))

    # ------------------------------------------------------------------
    # Shared stages
    # ------------------------------------------------------------------

    def _push_all(self, media_paths: List[str]) -> bool:
        # Reclaim what earlier runs left behind (failed or unconfirmed publishes) before adding
        # more. Only media this bot pushed more than a few hours ago is touched; a confirmed
        # publish deletes its own media at once (`_release_media_if_confirmed`).
        try:
            purge_pushed_media(self.device_id, log=self._log)
        except Exception as e:
            self._log("warning", f"Media purge skipped: {e}")

        self._pushed_paths = []
        for path in media_paths:
            self._status("uploading", f"Pushing media: {os.path.basename(path)}")
            remote_path = push_media(self.device_id, path)
            if not remote_path:
                return False
            self._pushed_paths.append(remote_path)
            trigger_media_scan(self.device_id, remote_path, path, log=self._log)
            time.sleep(scan_wait_for(path))
        return True

    def _launch_and_home(self) -> None:
        self._status("navigating", "Opening Instagram...")
        self._launch_app()
        self._match_selectors_to_the_app()
        if not self._reach_home():
            # A publication that failed leaves Instagram on the video editor, and Back does not
            # leave it: opened again as it was, the next publication never found Create. Not
            # restarted when home is reached: a restart would cut an upload still running.
            self._log("warning", "Home not reached from the screen Instagram was left on: restarting it")
            self._stop_app()
            self._launch_app()
            if not self._reach_home():
                self._log("warning", "Home not reached after the restart (continuing)")
        time.sleep(1.0)

    def _reach_home(self) -> bool:
        try:
            return bool(self._a["nav"].navigate_to_home())
        except Exception as e:
            self._log("warning", f"navigate_to_home raised: {e}")
            return False

    def _match_selectors_to_the_app(self) -> None:
        """The start step the automation and the scraping take after their restart: the launched
        Instagram made the active package, then the selectors matched to its installed version, to
        its package (a clone) and to the app language. Before the first selector: the way home looks
        for the tab bar by its ids and reopens Instagram by the active package; Create, Next and
        Share are localized."""
        from taktik.core.social_media.instagram.workflows.common import runtime_setup

        runtime_setup.activate_instagram_package(self.package_name)
        runtime_setup.prepare_instagram_selectors(
            device=self.device, package_name=self.package_name,
            installed_version_provider=self._installed_version, log=self._log)

    def _open_creation_and_gallery(self) -> Optional[dict]:
        """Open creation, dismiss the draft modal, select the destination tab for the
        publish type (POST/REEL/STORY) and ensure the gallery grid is visible.
        Returns an error dict on failure, else None."""
        self._status("navigating", "Opening creation...")
        if not self._tap(CC.create_button_flow_xpaths(), timeout=6):
            return self._error("create_not_found", "Create button not found")
        time.sleep(1.2)
        # Create reopens the last mode used: the story camera after a story.
        err = self._answer_permission_prompts()
        if err:
            return err

        if self._tap(CC.draft_dismiss_xpaths(), timeout=2):
            self._log("info", "Dismissed draft modal (Start new video)")
            time.sleep(0.8)

        # Select the destination tab (the create camera opens on the last-used mode, e.g.
        # REEL; carousel multi-select only exists under POST). Non-fatal: if creation
        # opened straight on the gallery the tabs are absent.
        if self._tap(CC.destination_tab_xpaths(self.post_type), timeout=3):
            self._log("info", f"Selected destination tab for {self.post_type}")
            time.sleep(0.8)
            err = self._answer_permission_prompts()
            if err:
                return err

        # Create can land on the camera instead of the gallery grid; open it if needed.
        self._ensure_gallery_open()
        return None

    def _show_media_whole(self) -> None:
        """Take the previewed media out of the square Instagram crops it to at every opening of the
        gallery: a 4:5 page lost its top and its bottom. The button is not drawn for every media
        (a video has none), and multi-select hides it."""
        if not self._present(CC.crop_toggle_xpath(), timeout=3):
            self._log("info", "No crop button on the preview, the media keeps Instagram's framing")
            return
        if self._tap(CC.crop_toggle_xpath(), timeout=2):
            self._log("info", "The media is shown whole, out of the square crop")
            time.sleep(0.8)

    def _select_carousel(self, count: int) -> bool:
        """Select the `count` newest media of the gallery as the pages of the carousel, in the
        caller's order. True only when the screen shows every one of them with its page number.

        Read on phones:
          1. Enabling multi-select selects the PREVIEWED thumbnail, not always the newest: the
             selection is cleared before the walk.
          2. Tapping the selected thumbnail in the preview deselects it.
          3. Instagram numbers the pages in TAP ORDER and the grid is date-sorted DESCENDING, so
             the first thumbnail is the media pushed LAST. Walking from `count` down to 1 taps
             `media_paths[0]` first and makes it page 1.
          4. The grid can scroll by a row after a tap, and the first thumbnail on screen is then an
             older media: positions count from the camera tile, at the top of the grid."""
        # Page 1 in the preview while the crop button is there: the whole carousel takes its format.
        self._tap_gallery_item(count)
        time.sleep(0.6)
        self._show_media_whole()

        for attempt in (1, 2):
            self._tap(CC.multi_select_xpaths(), timeout=4)
            time.sleep(0.6)
            self._clear_gallery_selection()
            for position in range(count, 0, -1):
                if self._tap_gallery_item(position):
                    time.sleep(0.4)
                else:
                    self._log("warning", f"Carousel item {position} not found")
            if self._carousel_is_complete(count):
                self._log("info", f"Carousel selection: {count}/{count} media, in order")
                return True
            if attempt == 1:
                # Multi-select off, then on again above: only the previewed media stays selected.
                self._tap(CC.multi_select_xpaths(), timeout=4)
                time.sleep(0.6)
        return False

    def _tap_gallery_item(self, position: int) -> bool:
        """Tap the media at `position` from the top of the gallery, 1 being the newest."""
        return self._bring_gallery_to_top() and self._tap(CC.gallery_item_from_top_xpath(position), timeout=4)

    def _bring_gallery_to_top(self, max_drags: int = 4) -> bool:
        """True once the first row of the gallery is on screen, at least half of it."""
        for drags in range(max_drags + 1):
            photo = self._photo()
            tile = photo.first(CC.gallery_camera_tile_xpath()) if photo is not None else None
            if tile is not None and tile.bounds:
                left, top, right, bottom = tile.bounds
                if 2 * (bottom - top) >= right - left:
                    return True
            grid = photo.first(CC.gallery_grid_view_xpath()) if photo is not None else None
            if drags < max_drags and grid is not None and grid.bounds:
                left, top, right, bottom = grid.bounds
                x = left + (right - left) * random.uniform(0.40, 0.60)
                start = top + (bottom - top) * random.uniform(0.08, 0.16)
                end = top + (bottom - top) * random.uniform(0.80, 0.90)
                human_drag_between_raw(self.device, (int(x), int(start)), (int(x), int(end)))
            time.sleep(0.6)
        self._log("warning", "The top of the gallery was not reached, its media cannot be told apart")
        return False

    def _carousel_is_complete(self, count: int, timeout: float = 3.0) -> bool:
        """True once the gallery shows the `count` newest media, and only them, numbered from the
        oldest to the newest."""
        expected = {position: count - position + 1 for position in range(1, count + 1)}
        if not self._bring_gallery_to_top():
            return False
        deadline = time.time() + timeout
        while True:
            pages = self._carousel_pages()
            if pages == expected:
                return True
            if time.time() > deadline:
                shown = "not read" if pages is None else pages
                self._log("warning", f"Carousel selection (gallery position: page) is {shown}, expected {expected}")
                return False
            time.sleep(0.4)

    def _carousel_pages(self) -> Optional[Dict[int, int]]:
        """The page Instagram gave each selected media, by position from the top of the gallery.
        None: the screen was not read, or does not show that top."""
        photo = self._photo()
        if photo is None or not photo.exists(CC.gallery_camera_tile_xpath()):
            return None
        pages: Dict[int, int] = {}
        for position, thumbnail in enumerate(photo.find(CC.gallery_items_from_top_xpath()), start=1):
            page = CC.carousel_page_of(thumbnail.content_desc)
            if page is not None:
                pages[position] = page
        return pages

    def _clear_gallery_selection(self, max_taps: int = 12) -> None:
        """Deselect every selected thumbnail, so that the walk starts from an empty selection."""
        for _ in range(max_taps):
            photo = self._photo()
            if photo is not None and not photo.exists(CC.selected_media_xpath()):
                return
            if not self._tap(CC.selected_media_xpath(), timeout=2):
                return
            time.sleep(0.3)
        self._log("warning", "Could not fully clear gallery selection before carousel")

    def _compose_and_share(self, caption: str, hashtags: List[str], stop_before_share: bool = False) -> dict:
        # Next-loop to the caption composer
        self._status("navigating", "Navigating to caption screen...")
        err = self._advance_to_composer()
        if err:
            return err

        # Caption + hashtags
        full_caption = self._build_caption(caption, hashtags)
        if full_caption:
            self._status("filling", "Entering caption...")
            if not self._fill_caption(full_caption):
                return self._error("caption_fill_failed", "Could not enter caption")
            time.sleep(0.5)

        # Rehearsal: the share button being on screen is the proof the flow reached the end.
        # Same order as the share below: Back only if the button is hidden, since Back on the
        # composer leaves it once the caption editor has been closed with OK.
        if stop_before_share:
            if not self._present(CC.share_button_xpaths(), timeout=6):
                self._dismiss_keyboard()
                if not self._present(CC.share_button_xpaths(), timeout=6):
                    return self._error("share_not_found", "Share button not found")
            self._status("success", f"{self.post_type} reached the share screen (not published)")
            self._log("info", f"Instagram {self.post_type}: stopped before sharing")
            return {"success": True, "message": f"{self.post_type} reached the share screen (not published)",
                    "error_type": None, "confirmed": False}

        # Share (the IME may still cover the footer button: dismiss + retry once)
        self._status("publishing", "Publishing...")
        if not self._tap(CC.share_button_xpaths(), timeout=6):
            self._dismiss_keyboard()
            if not self._tap(CC.share_button_xpaths(), timeout=6):
                return self._error("share_not_found", "Share button not found")

        verdict = self._wait_for_publish_commit()
        # The one look after a write: a refused publication is not a timeout.
        if look_for_action_block(self._block_detector(), after="publish"):
            return self._error("action_blocked", "Instagram refuses the publication (Try again later)")
        if verdict == "not_committed":
            self._keep_screen("publish_not_committed")
            return self._error(
                "publish_not_committed",
                "The caption screen is still open after Share: Instagram did not share it",
            )
        if verdict == "unseen":
            self._keep_screen("publish_unverified")
            return self._error(
                "publish_unverified",
                "Share was tapped, then Instagram was no longer on screen: look at the profile before "
                "publishing again",
            )

        label = self.post_type
        if self._wait_for_upload_confirmation():
            self._status("success", f"{label} published successfully")
            self._log("info", f"Instagram {label} published")
            return {"success": True, "message": f"{label} published successfully", "error_type": None,
                    "confirmed": True}
        self._keep_screen("publish_not_confirmed")
        self._log("warning", f"Instagram {label} shared; the end of its upload was not seen, pushed media kept")
        self._status("success", f"{label} shared (not confirmed on screen)")
        return {"success": True, "message": f"{label} shared (not confirmed on screen)", "error_type": None,
                "confirmed": False}

    def _publish_story(self, stop_before_share: bool = False) -> dict:
        """Story flow: enter (create '+' STORY tab OR feed tray) -> gallery -> select ->
        'Your story', each information window acknowledged on the way."""
        # Our own bubble before the share, read on the feed: the verdict compares it after.
        story_before = self._own_story_state()
        if self.story_via_feed:
            err = self._open_story_from_feed_tray()
        else:
            err = self._open_creation_and_gallery()
        if err:
            return err
        self._status("selecting", "Selecting media from gallery...")
        if not self._tap(CC.first_gallery_item_xpath(), timeout=6):
            return self._error("gallery_item_not_found", "Could not select media for story")
        time.sleep(1.0)
        # The editor can open under an information window that covers "Your story".
        windows = self._acknowledge_information_windows(CC.story_publish_xpaths())
        if not windows.ok:
            return self._information_window_error(windows)
        if stop_before_share:
            if not self._present(CC.story_publish_xpaths(), timeout=6):
                return self._error("share_not_found", "'Your story' button not found")
            self._status("success", "story reached the share screen (not published)")
            self._log("info", "Instagram story: stopped before sharing")
            return {"success": True, "message": "story reached the share screen (not published)",
                    "error_type": None, "confirmed": False}

        self._status("publishing", "Publishing story...")
        if not self._tap(CC.story_publish_xpaths(), timeout=6):
            # A window that came up after the button showed: acknowledged, then one more try.
            windows = self._acknowledge_information_windows(CC.story_publish_xpaths())
            if not windows.ok:
                return self._information_window_error(windows)
            if not (windows.acknowledged and self._tap(CC.story_publish_xpaths(), timeout=6)):
                return self._error("share_not_found", "'Your story' button not found")
        # The same kind of window can also follow the share.
        self._acknowledge_information_windows(wait_s=4.0)
        verdict = self._wait_for_story_commit(story_before)
        if look_for_action_block(self._block_detector(), after="story publish"):
            return self._error("action_blocked", "Instagram refuses the story (Try again later)")
        if verdict == "not_committed":
            return self._error("publish_not_committed", "Story editor still open: the story was not shared")
        if verdict == "confirmed":
            self._status("success", "Story published successfully")
            self._log("info", "Instagram story published")
            return {"success": True, "message": "story published successfully", "error_type": None,
                    "confirmed": True}
        self._log("warning", "Instagram story shared; our story was not seen in the tray, pushed media kept")
        self._status("success", "Story shared (not confirmed on screen)")
        return {"success": True, "message": "story shared (not confirmed on screen)", "error_type": None,
                "confirmed": False}

    def _open_story_from_feed_tray(self) -> Optional[dict]:
        """2nd story entry: tap our own bubble in the feed reels tray, then ensure the
        gallery grid is visible. Returns an error dict on failure, else None."""
        self._status("navigating", "Opening story from feed tray...")
        if not self._tap(CC.feed_story_tray_add_xpaths(), timeout=6):
            return self._error("story_tray_not_found", "Feed 'Add to story' bubble not found")
        time.sleep(1.2)
        err = self._answer_permission_prompts()
        if err:
            return err
        self._ensure_gallery_open()
        return None

    def _answer_permission_prompts(self) -> Optional[dict]:
        """The camera opening makes Android ask for the camera, then the microphone: answered
        "Only this time", never a lasting grant. Skipped as soon as the gallery grid shows (no
        camera). Returns an error dict when a prompt is left on screen, else None."""
        outcome = allow_prompts_this_time_only(
            self._a["click"].device,
            unless_on_screen=CC.gallery_grid_xpaths(),
            log=self._log,
        )
        self.permission_prompts_answered += outcome.answered
        if outcome.ok:
            return None
        return self._error(
            "permission_prompt_unanswered",
            f"Android permission prompt left unanswered ({outcome.unanswered}): {outcome.question}",
        )

    def _acknowledge_information_windows(self, unless_on_screen=(), wait_s: float = 6.0) -> InformationWindows:
        """Close Instagram's information windows without accepting what they offer (their "OK", or
        the area above a sheet). Stops waiting as soon as `unless_on_screen` shows: nothing touched
        then."""
        outcome = acknowledge_information_windows(
            self._a["click"].device,
            unless_on_screen=unless_on_screen,
            wait_s=wait_s,
            log=self._log,
        )
        self.information_windows_acknowledged += outcome.acknowledged
        return outcome

    def _information_window_error(self, windows: InformationWindows) -> dict:
        return self._error(
            "information_window_unanswered",
            f"Instagram window left on screen: {windows.left_on_screen}",
        )

    # ------------------------------------------------------------------
    # Stage helpers
    # ------------------------------------------------------------------

    def _advance_to_composer(self, max_taps: int = 3) -> Optional[dict]:
        """Tap Next (dismissing optional OK modals) until the caption field appears. Returns an
        error dict on failure, else None.

        The video editor Next opens asks Android for the camera when this app session holds no
        grant (Pixel 3a, Instagram 410, 2026-09-28: the prompt over "Edit video" after the gallery's
        Next): answered "Only this time" before the next tap, as when creation opens.

        Instagram also lays a promotional sheet over that editor ("Edits", Pixel 3 and C57S): Next
        stays in the tree under the sheet's "Get App". The sheet is closed first, and a Next that a
        sheet covers is never tapped, whenever the sheet comes up."""
        composer = CC.composer_xpaths()
        for _ in range(max_taps):
            if self._a["click"]._is_element_present(composer):
                return None
            err = self._answer_permission_prompts()
            if err:
                return err
            windows = self._acknowledge_information_windows(composer, wait_s=_EDITOR_WINDOW_WAIT_S)
            if not windows.ok:
                return self._information_window_error(windows)
            # Optional post-selection modal ("OK")
            self._tap(CC.post_selection_ok_xpaths(), timeout=1)
            if not self._tap(CC.next_button_xpaths(), timeout=4, keep_out=[POPUP_SELECTORS.promo_sheet]):
                self._log("debug", "No Next button to tap on this screen")
            time.sleep(1.0)
        if self._a["click"]._is_element_present(composer):
            return None
        elsewhere = self._app_in_front_of_instagram()
        return self._error(
            "composer_not_reached",
            f"Caption screen was not reached: {elsewhere} is on screen, not Instagram" if elsewhere
            else "Caption screen was not reached",
        )

    def _ensure_gallery_open(self) -> None:
        """If the create flow landed on the camera, open the gallery picker."""
        if self._a["click"]._is_element_present(CC.gallery_grid_xpaths()):
            return
        self._log("info", "Gallery grid not visible; opening gallery from camera")
        if self._tap(CC.gallery_open_xpaths(), timeout=3):
            self._a["click"]._wait_for_element(CC.gallery_grid_xpaths(), timeout=5, silent=True)

    def _fill_caption(self, text: str) -> bool:
        # Before the tap: a keyboard switched after it can cost the field its focus.
        self._a["kb"]._ensure_taktik_keyboard()
        if not self._tap(CC.composer_xpaths(), timeout=5):
            self._log("warning", "Caption field not focusable")
            return False
        time.sleep(0.4)
        try:
            # clear_first: the composer can restore a previous draft caption; clearing
            # avoids appending a duplicate.
            typed = bool(self._a["kb"].type_text(self._with_last_tag_closed(text), clear_first=True,
                                                 human_typing=True))
        except Exception as e:
            self._log("warning", f"type_text failed: {e}")
            return False
        # Tapping the caption opens a full-screen editor (custom auto-typing IME). The
        # footer Share button is hidden there; confirm with OK to return to the composer.
        # Back does NOT dismiss the custom IME, so OK is the reliable path.
        if not self._tap(CC.caption_confirm_xpaths(), timeout=4):
            self._dismiss_keyboard()
        time.sleep(0.6)
        return typed

    @staticmethod
    def _with_last_tag_closed(text: str) -> str:
        """The caption, a space added when it ends on a hashtag or a mention.

        While the cursor is on one, Instagram lists its suggestions. Under a short caption the list
        opens below; over a long one it opens above, on the editor's "OK": the tap took a suggestion
        instead, and the editor stayed open (Pixel 3, Instagram 410). A space closes the list."""
        words = text.split()
        return f"{text} " if words and words[-1][0] in "#@" else text

    def _dismiss_keyboard(self) -> None:
        """Press back once to close the soft keyboard (fallback when OK is not found)."""
        try:
            self.device.press("back")
            time.sleep(0.5)
        except Exception as e:
            self._log("debug", f"keyboard dismiss skipped: {e}")

    def _wait_for_publish_commit(self, timeout: float = 120.0, poll_s: float = 2.0) -> str:
        """Post, reel, carousel: what the screen says once Share was tapped.

        "shared": Instagram is on screen and its composer (the caption field) is gone.
        "not_committed": the composer is still there at `timeout`, nothing was shared.
        "unseen": the screen was not read, or another app stayed in front of Instagram: the share may
        have gone through. Not the story's verdict: its editor has no caption field."""
        composer = CC.composer_xpaths()
        polls = max(1, int(timeout / poll_s))
        deadline = time.monotonic() + timeout
        composer_open = False
        for _ in range(polls):
            photo = self._photo()
            if photo is not None:
                composer_open = photo.exists(composer)
                if not composer_open and not self._app_in_front_of_instagram():
                    # settle so an upload progress screen can take over
                    time.sleep(1.5)
                    return "shared"
            if time.monotonic() > deadline:
                break
            time.sleep(poll_s)
        return "not_committed" if composer_open else "unseen"

    def _wait_for_upload_confirmation(self, timeout: float = UPLOAD_LONGEST_S, poll_s: float = 2.0,
                                      appear_s: float = 10.0, lost_s: float = 180.0) -> bool:
        """Post, reel, carousel: True once Instagram's upload indicator (the feed's pending row,
        the Reels upload snackbar) was seen, then gone, Instagram still on screen. An indicator
        still up is waited for until `timeout`. False when nothing proves the upload ended: not
        seen within `appear_s`, gone for `lost_s` from a screen that is not Instagram's or cannot
        be read, or still up at `timeout`. Reads only."""
        polls = max(1, int(timeout / poll_s))
        appear_polls = max(1, int(appear_s / poll_s))
        lost_polls = max(1, int(lost_s / poll_s))
        polls_a_minute = max(1, int(60.0 / poll_s))
        started = time.monotonic()
        last_seen = None
        for index in range(polls):
            photo = self._photo()
            if photo is not None and photo.exists(CC.pending_upload_xpaths()):
                last_seen = index
                if index and index % polls_a_minute == 0:
                    self._log("info", f"Instagram is still uploading after {time.monotonic() - started:.0f} s")
            elif last_seen is None:
                if index + 1 >= appear_polls:
                    return False
            elif photo is not None and not self._app_in_front_of_instagram():
                return True
            elif index - last_seen >= lost_polls:
                return False
            if time.monotonic() - started > timeout:
                break
            time.sleep(poll_s)
        return False

    def _own_story_state(self, photo=None) -> Optional[str]:
        """Our own bubble of the feed tray, seen whole: "posted" (its ring is on), "empty" (no
        ring; its "Add to story" badge stays either way). None when it is not seen whole (not on
        the feed, tray scrolled). Reads only."""
        photo = self._photo() if photo is None else photo
        if photo is None:
            return None
        avatar = photo.first(CC.own_story_avatar_xpath())
        bounds = getattr(avatar, "bounds", None) if avatar is not None else None
        if not bounds:
            return None
        width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
        if width <= 0 or height < 0.8 * width:
            return None
        return "posted" if photo.exists(CC.own_story_ring_xpath()) else "empty"

    def _wait_for_story_commit(self, story_before: Optional[str], timeout: float = 120.0,
                               poll_s: float = 2.0) -> str:
        """The story's verdict, from our own bubble of the feed tray.

        "confirmed": the bubble showed no story before the share and shows ours now. "shared":
        back on the feed but nothing to compare (a story of ours was already up, or the bubble was
        not read before), or ours not seen before `timeout`. "not_committed": the editor's "Your
        story" button is still on screen at `timeout`. A window laid over the feed after the share
        is acknowledged on the way (never its settings action).
        """
        polls = max(1, int(timeout / poll_s))
        deadline = time.monotonic() + timeout
        back_on_feed = False
        photo = None
        for _ in range(polls):
            photo = self._photo()
            state = self._own_story_state(photo)
            if state is not None:
                back_on_feed = True
                if story_before != "empty":
                    return "shared"
                if state == "posted":
                    return "confirmed"
            else:
                self._acknowledge_information_windows(CC.own_story_avatar_xpath(), wait_s=poll_s)
            if time.monotonic() > deadline:
                break
            time.sleep(poll_s)
        # The tray's own label reads "Your story" too: the editor is that button off the tray.
        editor_open = (photo is not None and photo.exists(CC.story_publish_xpaths())
                       and not photo.exists(CC.own_story_bubble_xpath()))
        if not back_on_feed and editor_open:
            return "not_committed"
        return "shared"

    def _release_media_if_confirmed(self, result: dict) -> dict:
        """Delete from the phone the media this run pushed, once the publish is confirmed.
        A failed, rehearsed or unconfirmed publish keeps them for the age purge."""
        if not (result.get("success") and result.get("confirmed")):
            return result
        try:
            released = delete_pushed_media(self.device_id, list(getattr(self, "_pushed_paths", [])), log=self._log)
        except Exception as e:
            self._log("warning", f"Pushed media not deleted: {e}")
            released = 0
        return {**result, "media_released": released}

    def _keep_screen(self, moment: str) -> None:
        """Keep what the phone shows when the end of a publication is not proved: the only witness of
        a screen nobody has read yet."""
        capture_screen_snapshot(self._a["click"].device, moment)

    def _photo(self):
        """One read of the screen (the facade's snapshot), or None when it cannot be read."""
        try:
            return self._a["click"].device.snapshot()
        except Exception as e:
            self._log("debug", f"screen not read: {e}")
            return None

    # ------------------------------------------------------------------
    # Misc helpers
    # ------------------------------------------------------------------

    def _launch_app(self) -> None:
        """Launch Instagram (clone-aware), mirroring AppManagementMixin._open_instagram."""
        pkg = self.package_name
        try:
            if pkg.startswith("com.taktik."):
                self.device.shell(
                    ["am", "start", "-n", f"{pkg}/com.instagram.mainactivity.LauncherActivity"]
                )
            else:
                self.device.app_start(pkg)
        except Exception as e:
            self._log("warning", f"App launch failed (non-fatal): {e}")
        time.sleep(3.0)

    def _stop_app(self) -> None:
        try:
            self.device.app_stop(self.package_name)
        except Exception as e:
            self._log("warning", f"App stop failed (non-fatal): {e}")
        time.sleep(1.0)

    def _tap(self, selectors, timeout: float = 4.0, keep_out: Optional[List[str]] = None) -> bool:
        """`keep_out`: elements drawn over the target, that the tap must never land on."""
        return bool(self._a["click"]._find_and_click(selectors, timeout=timeout, keep_out=keep_out))

    def _app_in_front_of_instagram(self) -> Optional[str]:
        """The package on screen when it is not an Instagram; None when it is one, or when the
        phone does not say."""
        return paquet_etranger(self.device, "instagram", force=True)

    def _present(self, selectors, timeout: float = 4.0) -> bool:
        """True if any selector is on screen, WITHOUT touching it.

        Used by the rehearsal mode: reaching the share button proves the whole navigation worked,
        and not tapping it is what keeps the run from publishing anything.
        """
        device = self._a["click"].device
        if isinstance(selectors, str):
            selectors = [selectors]
        deadline = time.time() + timeout
        while time.time() < deadline:
            for selector in selectors:
                try:
                    if device.xpath(selector).exists:
                        return True
                except Exception:
                    continue
            time.sleep(0.3)
        return False

    @staticmethod
    def _build_caption(caption: str, hashtags: List[str]) -> str:
        parts: List[str] = []
        caption = (caption or "").strip()
        if caption:
            parts.append(caption)
        tags = [f"#{str(t).lstrip('#').strip()}" for t in (hashtags or []) if str(t).strip()]
        if tags:
            parts.append(" ".join(tags))
        return "\n".join(parts)

    def _block_detector(self):
        """The production block detector the navigation actions carry (None without them)."""
        return getattr(self._a.get("nav"), "problematic_page_detector", None)

    def _error(self, error_type: str, message: str) -> dict:
        self._log("error", message)
        return {"success": False, "message": message, "error_type": error_type}
