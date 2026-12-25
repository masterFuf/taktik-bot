"""Publishing gates for Instagram compat diagnostics (Cartography Lab).

Steps of `InstagramPostWorkflow`, the one publishing workflow (desktop publish bridge, CLI
`taktik publish`); the whole flow is on the workflow test bench, which runs it with
`stop_before_share`. The Lab actions of the older `ContentWorkflow` went with it.
"""

from bridges.tools.lab.actions.instagram import action
from taktik.core.social_media.instagram.ui.selectors.surfaces.content_creation import (
    CONTENT_CREATION_SELECTORS as CC,
)


def _post_workflow(a):
    # InstagramPostWorkflow uses the RAW device (app_start/shell/xpath) + auto-detects the
    # active package — same object the prod publish bridge passes (self._connection.device).
    from taktik.core.social_media.instagram.workflows.publish.post_workflow import InstagramPostWorkflow
    raw = getattr(a.device, "device", a.device)
    device_id = getattr(a.device, "device_id", None) or "lab"
    return InstagramPostWorkflow(raw, device_id)


@action("publish.advance_to_composer")
def advance_to_composer(a, p):
    """Publish gate: advance from the gallery/editor to the composer screen, a promotional sheet over
    the video editor closed on the way, its action never tapped
    (InstagramPostWorkflow._advance_to_composer): make-or-break of the publish flow."""
    workflow = _post_workflow(a)
    err = workflow._advance_to_composer()
    closed = workflow.information_windows_acknowledged
    if err:
        return {"success": False, "message": err["message"],
                "details": {"windows_closed": closed, "error_type": err["error_type"]}}
    return {"success": True, "message": f"composer reached, windows closed on the way: {closed}",
            "details": {"windows_closed": closed}}


@action("publish.answer_permission_prompts")
def answer_permission_prompts(a, p):
    """Publish gate: answer Android's camera then microphone prompts "Only this time", never a
    lasting grant (InstagramPostWorkflow._answer_permission_prompts). No prompt: nothing tapped."""
    workflow = _post_workflow(a)
    err = workflow._answer_permission_prompts()
    answered = workflow.permission_prompts_answered
    if err:
        return {"success": False, "message": err["message"],
                "details": {"answered": answered, "error_type": err["error_type"]}}
    return {"success": True, "message": f"permission prompts answered only this time: {answered}",
            "details": {"answered": answered}}


@action("publish.dismiss_story_promo")
def dismiss_story_promo(a, p):
    """Publish gate: close Instagram's information window over the story or the video editor without
    accepting what it offers: the "OK" of a promo dialog, never "View settings"; the area above a
    promotional sheet, never its action (InstagramPostWorkflow._acknowledge_information_windows, run
    before "Your story" and before Next). No window, or "Your story" already showing: nothing tapped."""
    workflow = _post_workflow(a)
    windows = workflow._acknowledge_information_windows(CC.story_publish_xpaths())
    if not windows.ok:
        return {"success": False, "message": f"window left on screen: {windows.left_on_screen}",
                "details": {"acknowledged": windows.acknowledged,
                            "error_type": "information_window_unanswered"}}
    return {"success": True, "message": f"information windows acknowledged: {windows.acknowledged}",
            "details": {"acknowledged": windows.acknowledged}}


@action("publish.ensure_gallery_open")
def ensure_gallery_open(a, p):
    """Publish gate: ensure the gallery grid is open from the camera/creation screen
    (InstagramPostWorkflow._ensure_gallery_open)."""
    _post_workflow(a)._ensure_gallery_open()
    return {"success": True, "message": "ensure_gallery_open ran"}


def _timeout(p, default: float) -> float:
    try:
        return float(p.get("timeout") or default)
    except (TypeError, ValueError):
        return default


@action("publish.wait_publish_commit")
def wait_publish_commit(a, p):
    """Publish gate: the share verdict of a post, reel or carousel after "Share"
    (InstagramPostWorkflow._wait_for_publish_commit): "shared" once the composer closed with Instagram
    still on screen, "not_committed" when it stays open, "unseen" when Instagram is no longer on
    screen. Not the story's: see `publish.wait_story_published`. Param: timeout (seconds, default 120)."""
    verdict = _post_workflow(a)._wait_for_publish_commit(timeout=_timeout(p, 120.0))
    return {"success": verdict == "shared", "message": f"publish verdict: {verdict}",
            "details": {"verdict": verdict}}


@action("publish.show_media_whole")
def show_media_whole(a, p):
    """Publish gate: on the gallery of a post, before multi-select, take the previewed media out of
    the square Instagram crops it to (InstagramPostWorkflow._show_media_whole). The button gives no
    state and goes back and forth: run it once per opening of the gallery. No button (a video, a
    media already in multi-select): nothing tapped."""
    workflow = _post_workflow(a)
    drawn = workflow._present(CC.crop_toggle_xpath(), timeout=3)
    workflow._show_media_whole()
    return {"success": True, "message": "media shown whole" if drawn else "no crop button",
            "details": {"button_found": drawn}}


@action("publish.select_carousel")
def select_carousel(a, p):
    """Publish gate: from the gallery of a post, select the N newest media as the pages of a carousel,
    the oldest first, whole and not cropped, then read their numbers back
    (InstagramPostWorkflow._select_carousel). Success only when the screen shows them all in order.
    Param: count (default 2)."""
    workflow = _post_workflow(a)
    count = max(2, int(p.get("count") or 2))
    complete = workflow._select_carousel(count)
    return {"success": complete, "message": f"carousel of {count}: {'complete' if complete else 'not complete'}",
            "details": {"count": count, "pages_by_grid_position": workflow._carousel_pages()}}


@action("publish.wait_upload_finished")
def wait_upload_finished(a, p):
    """Publish gate: after the share of a post, reel or carousel, wait for Instagram's upload
    indicator (feed pending row, Reels snackbar) to come and go
    (InstagramPostWorkflow._wait_for_upload_confirmation). Its verdict alone deletes the pushed
    media. Reads only. Param: timeout (seconds, default 1800, the wait of a publication)."""
    from taktik.core.social_media.instagram.workflows.publish.post_workflow import UPLOAD_LONGEST_S

    ok = _post_workflow(a)._wait_for_upload_confirmation(timeout=_timeout(p, UPLOAD_LONGEST_S))
    return {"success": bool(ok), "message": f"upload finished on screen={ok}"}


@action("publish.read_own_story")
def read_own_story(a, p):
    """Read our own bubble of the feed tray (InstagramPostWorkflow._own_story_state): "posted"
    (seen whole, its ring on), "empty" (seen whole, no ring), or unread (not on the feed, tray
    scrolled). Reads only, no gesture."""
    state = _post_workflow(a)._own_story_state()
    return {"success": state is not None, "message": f"own story: {state or 'not read'}",
            "details": {"state": state}}


@action("publish.wait_story_published")
def wait_story_published(a, p):
    """Publish gate: the story's verdict after "Your story" (InstagramPostWorkflow._wait_for_story_commit):
    "confirmed" when our bubble goes from `before` ("empty") to its ring on, "shared" when back
    on the feed with nothing to compare, "not_committed" when the editor stays open. Reads only,
    except an information window over the feed, closed by its "OK".
    Params: before ("empty" or "posted", from `publish.read_own_story`), timeout (seconds, default 120)."""
    before = str(p.get("before") or "empty")
    verdict = _post_workflow(a)._wait_for_story_commit(before, timeout=_timeout(p, 120.0))
    return {"success": verdict == "confirmed", "message": f"story verdict: {verdict}",
            "details": {"verdict": verdict, "before": before}}
