"""Instagram INTELLIGENT feed scroll — one cohesive capability.

`FeedScrollMixin` browses the feed like a human: it advances ONE decisive gesture per post (real
OS fling), frames the post and stops only once its engagement bar (metadata) is in view, skips
Sponsored ads and Suggested/recommended units, expands & reads truncated captions, browses carousel
slides, and dwells for a content-aware time. It is a pure mixin: the host class (`ScrollActions`)
provides `self.device`, `self.screen_width/height`, `self.logger`, and the humanized gesture
primitives (`_strong_flick`/`_long_drag`, from the shared `GestureMixin`).

Internal sections: PERCEPTION (read the feed state + recover to it) · ENGINE (advance to the next
real post) · READING (caption/carousel + dwell) · SESSION (`browse_feed`). UI signatures come from
the centralized `FeedScrollSelectors`; the humanized gesture/dwell toolkit lives in
`taktik.core.shared.behavior`. Full design log: `internal docs`.
"""

import re
import time
import random
from typing import Callable, Optional, Dict, Any, List

from taktik.core.social_media.instagram.ui.selectors.surfaces.feed import FEED_SCROLL_SELECTORS as FS, FEED_SELECTORS
from taktik.core.social_media.instagram.actions.atomic.scroll.post_reading import PostReadingMixin, _BOUNDS_RE

# Feed-scroll tunables. These are SEEDS to calibrate on the Lab from the measured coast and
# landing (logged every call). Key insight (proven from real dumps): the feed advance is OS
# FLING INERTIA, not finger distance — a real fling coasts ~3x past the finger, so a strong
# flick's finger travel is small (~0.3h) yet it reveals a whole post (pitch ~0.9h).
_FLICK_FINGER_H = (0.30, 0.40)      # decisive flick finger travel (× screen height)
_FLICK_VEL_PXS = (9000.0, 13000.0)  # flick release velocity px/s (>> Android fling floor)
_DRAG_FINGER_H = (0.80, 0.90)       # continuous-drag finger travel (× screen height)
_DRAG_VEL_PXS = (1500.0, 2200.0)    # drag velocity px/s (slow → 1:1 track, no coast)
# Flick is the workhorse: it coasts (real OS fling), matches the real human data (which has NO
# long drags — humans flick), and a FAST fling escapes a feed video's touch region. The slow
# `drag` is kept only as a rare variant; on a full-screen video it can be captured by the player.
# A geste-level `skim` (2 flicks at once) was REMOVED (#27): it overshot organic posts into the
# ad/suggestion block and counted as a `filler_run`, falsely tripping `reached_tail` — and it is
# redundant with `browse_feed.skip_prob`, which skips a post by advancing to a REAL one (no junk
# overshoot). The gesture is now always ONE decisive advance. These weights are the long-run
# baseline; session memory turns them into short coherent brisk/steady/deliberate bursts.
_MODE_WEIGHTS = (("flick", 0.85), ("drag", 0.15))
# A post is "framed" only when its header sits in the very top of the screen — otherwise the
# previous post still fills the top and we stopped "in the middle of a post".
_LAND_GOOD_MAX = 0.12               # incoming header y / h ≤ this ⇒ post framed at top (done)
_LAND_TARGET = 0.05                 # where the correction drag lands the header (just under the top)
_MIN_SMOOTH_CORRECTION_H = 0.10     # below this, touch-slop exit would consume most of the drag
# A post left with its header above the top of the list is pulled back down by this share of the
# screen at a time: its header was hidden by less than what the post is taller than the list.
_HEADER_PULL_BACK_H = (0.12, 0.18)
_HEADER_PULL_BACKS = 2              # pulls at most, each followed by a look at the screen
# Session exhaustion: the followed feed is declared spent only after this many CONSECUTIVE gestures
# that saw nothing but ads/suggestions. One filler run (a normal 2-3 ad block between real posts) is
# NOT the tail — at 2 runs in a row we have glided past ~4-6 junk units with no organic post, which a
# human reads as "you're all caught up" and stops. A real post anywhere in between resets the count.
_TAIL_FILLER_RUNS = 2

class FeedScrollMixin(PostReadingMixin):
    """Mixin: the intelligent Instagram feed scroll (perception, engine, reading, session). Host
    must expose `self.device`, `self.screen_width/height`, `self.logger`, and the gesture
    primitives `_strong_flick`/`_long_drag` (from the shared `GestureMixin`)."""

    # The host's flick, declared as an interface would be (no value: nothing is shadowed).
    _strong_flick: Callable[..., bool]

    # ── PERCEPTION: read the feed state, and recover to the feed ───────────────────

    def _read_feed_anchors(self) -> Dict[str, Any]:
        """One hierarchy dump → feed post anchors (header tops, like-row tops), the fixed
        top-bar / tab-bar boundaries (device px), and a surface flag.

        `on_feed` is False when we are NOT on the scrollable feed — most importantly the
        full-screen Reels viewer (`root_clips_layout` present *without* any feed marker).
        The feed itself can embed an inline reel (clips_* AND feed markers together), which
        stays on_feed=True; only the standalone reel viewer flips it False."""
        headers: List[int] = []
        posts: List[tuple] = []      # (header_top_y, username) to identify the dominant post
        header_rows: List[int] = []  # tops of the full header rows (the framed post's own anchor)
        list_top: Optional[int] = None
        likes: List[int] = []
        ad_tops: List[int] = []      # tops of the ad markers: "Sponsorisé(e)" / "Sponsored" / "Ad"
        sugg_tops: List[int] = []    # tops of "Suggestions" / "Suggested" markers (recommended posts/reels)
        top_bar_bottom: Optional[int] = None
        tab_top: Optional[int] = None
        has_feed_marker = False
        has_clips_root = False
        has_profile = False   # we mis-tapped onto a profile (e.g. the post author)
        video_band: Optional[tuple] = None  # (top, bottom) of the inline playing video/reel
        # All UI signatures come from FS (FeedScrollSelectors). NB: `clips_tab` is just the Reels
        # nav button (always present) — the actual inline video is `FS.video_ids`.
        try:
            photo = self.device.snapshot()
            # Ce dump est deja paye : le donner a l'anneau des ecrans ne coute rien a l'appareil,
            # et c'est le passage le plus frequent d'un run Instagram.
            try:
                from taktik.core.shared.diagnostics.screen_ring import noter as _noter_ecran
                _noter_ecran(photo.xml, platform='instagram', note='feed_scroll')
            except Exception:  # noqa: BLE001
                pass
            root = photo.root
            remember_geometry = getattr(self, "_remember_post_action_geometry", None)
            if callable(remember_geometry):
                remember_geometry(root)
            for node in root.iter():
                # Ad marker: the "Sponsorisé(e)" / "Sponsored" label lives in a content-desc
                # (on the media or a label), often on a node without a resource-id → check first.
                cd = node.get("content-desc") or ""
                cdl = cd.lower()
                if cd and any(tok in cdl for tok in FS.ad_desc_tokens):
                    ma = _BOUNDS_RE.search(node.get("bounds", ""))
                    if ma:
                        ad_tops.append(int(ma.group(2)))
                # Suggested/recommended unit ("Suggestion Photo de…", "Suggested reels …"): IG
                # inserts these in the feed (often once the followed posts run out). We skip them
                # like ads — a normal user does not engage with the recommendation tail.
                if cd and (cdl.startswith(FS.suggested_desc_prefixes)
                           or any(s in cdl for s in FS.suggested_desc_contains)):
                    ma = _BOUNDS_RE.search(node.get("bounds", ""))
                    if ma:
                        sugg_tops.append(int(ma.group(2)))
                rid = node.get("resource-id", "")
                if not rid:
                    continue
                short = rid.rsplit("/", 1)[-1]
                if short == FS.secondary_label_id:
                    if (node.get("text") or "").strip().lower().startswith(FS.suggested_label_prefix):
                        ms = _BOUNDS_RE.search(node.get("bounds", ""))
                        if ms:
                            sugg_tops.append(int(ms.group(2)))
                if short == FS.clips_root_id:
                    has_clips_root = True
                if short in FS.profile_ids:
                    has_profile = True
                if short in FS.feed_marker_ids:
                    has_feed_marker = True
                m = _BOUNDS_RE.search(node.get("bounds", ""))
                if not m:
                    continue
                top, bottom = int(m.group(2)), int(m.group(4))
                # One anchor per node: each kind is kept, then the next node.
                if short == FS.header_id:
                    headers.append(top)
                    user = (node.get("text") or node.get("content-desc") or "").strip()
                    posts.append((top, user))
                    continue
                if short == FS.profile_header_id:
                    header_rows.append(top)
                    continue
                if short == FS.post_list_id and list_top is None:
                    list_top = top
                    continue
                if short == FS.like_button_id:
                    likes.append(top)
                    continue
                if short == FS.action_bar_id:
                    top_bar_bottom = bottom
                    continue
                if short == FS.tab_bar_id:  # tab_bar_shadow has no top we care about
                    tab_top = top
                    continue
                if short in FS.video_ids and (
                        video_band is None or (bottom - top) > (video_band[1] - video_band[0])):
                    video_band = (top, bottom)
            # The sponsored label as the Feed reads it (`FEED_SELECTORS.sponsored_indicators`, by
            # language): Instagram 410 in English labels an ad "Ad" under its author, and a video
            # ad carries no "Sponsored" description anywhere on the screen.
            for selector in FEED_SELECTORS.sponsored_indicators:
                for label in photo.find(selector):
                    if label.bounds:
                        ad_tops.append(label.bounds[1])
        except Exception as e:
            self.logger.debug(f"feed anchor read failed: {e}")
            return {"headers": [], "posts": [], "header_rows": [], "list_top": None,
                    "likes": [], "ad_tops": [], "sugg_tops": [],
                    "top": int(self.screen_height * 0.10),
                    "tab": int(self.screen_height * 0.92), "on_feed": False, "video_band": None,
                    "surface": "unknown"}
        on_feed = has_feed_marker and not (has_clips_root and not has_feed_marker)
        surface = ("feed" if on_feed else "profile" if has_profile
                   else "reel" if has_clips_root else "other")
        return {
            "headers": sorted(headers),
            "posts": sorted(posts),
            "header_rows": sorted(header_rows),
            "list_top": list_top,
            "likes": sorted(likes),
            "ad_tops": sorted(ad_tops),
            "sugg_tops": sorted(sugg_tops),
            "top": top_bar_bottom if top_bar_bottom is not None else int(self.screen_height * 0.10),
            "tab": tab_top if tab_top is not None else int(self.screen_height * 0.92),
            "on_feed": on_feed,
            # Where we are when off-feed, so recovery can be targeted (profile vs reel viewer).
            "surface": surface,
            "video_band": video_band,
        }

    def _tap_xpath(self, xpath: str) -> bool:
        """Best-effort click on the first match of an xpath; False if absent/failed."""
        try:
            el = self.device.xpath(xpath)
            if el.exists:
                el.click()
                return True
        except Exception as e:
            self.logger.debug(f"tap {xpath[:40]} failed: {e}")
        return False

    def _recover_to_feed(self, anchors: Dict[str, Any], max_attempts: int = 3):
        """Return (anchors, dumps) after trying to get back to the feed from wherever a mis-tap
        left us (a profile, the Reels viewer, …). The previous code pressed device.back() 3×
        blindly — which on a profile with an overlay was swallowed (3 identical dumps). Here we
        use TARGETED, verified, escalating strategies and stop as soon as we are back on feed.
        """
        dumps = 0
        for _ in range(max_attempts):
            if anchors.get("on_feed"):
                return anchors, dumps
            self.logger.debug(f"📰 off-feed (surface={anchors.get('surface')}) — recovering")
            acted = (
                # 1) the in-app top-left back arrow (a real click, not a swallowed key event)
                self._tap_xpath(FS.back_button_xpath)
                # 2) the Home/feed bottom tab if the nav bar is present
                or self._tap_xpath(FS.feed_tab_xpath)
                or self._tap_xpath(FS.home_tab_xpath)
            )
            if not acted:
                # 3) last resort: system back
                try:
                    self.device.back()
                except Exception:
                    pass
            time.sleep(random.uniform(0.6, 1.0))
            anchors = self._read_feed_anchors()
            dumps += 1
        return anchors, dumps

    def _metadata_visible(self, anchors: Dict[str, Any]):
        """Is the dominant (topmost) on-screen post's ENGAGEMENT BAR visible above the tab bar?
        The like/comment row (`row_feed_button_like`/`_comment`) — not the header — is the real
        proof a post is shown in FULL: the header only tells us a new post started, the metadata
        at the bottom tells us we actually display the whole post. Returns (visible, like_y/h).
        None ratio when the dominant post has no engagement bar on screen (e.g. a tall post whose
        bar is below the fold, or a full-screen reel)."""
        headers = sorted(y for y in anchors.get("headers", []) if y >= 0)
        if not headers:
            return (False, None)
        hdr = headers[0]
        tab = anchors.get("tab") or int(0.92 * self.screen_height)
        below = sorted(ly for ly in anchors.get("likes", []) if ly >= hdr)
        if not below:
            return (False, None)
        ly = below[0]
        return (ly <= tab, ly / float(self.screen_height))

    def _dominant_has_marker(self, anchors: Dict[str, Any], tops_key: str) -> bool:
        """Is a marker (`tops_key`) attributed to the DOMINANT on-screen post — i.e. it sits
        between that post's header and the next post's header? (No feed header but markers present
        = a full-screen unit → counts.) Shared by the ad and suggested-content detectors."""
        tops = anchors.get(tops_key) or []
        if not tops:
            return False
        headers = sorted(y for y in anchors.get("headers", []) if y >= 0)
        if not headers:
            return True
        hdr = headers[0]
        nxt = next((y for y in headers if y > hdr), self.screen_height * 3)
        lo = hdr - 0.08 * self.screen_height
        return any(lo <= t < nxt for t in tops)

    def _dominant_is_ad(self, anchors: Dict[str, Any]) -> bool:
        """The dominant on-screen post is a Sponsored ad ("Sponsorisé(e)"/"Sponsored")."""
        return self._dominant_has_marker(anchors, "ad_tops")

    def _dominant_is_suggested(self, anchors: Dict[str, Any]) -> bool:
        """The dominant on-screen post is a Suggested/recommended unit ("Suggestions" label /
        "Suggestion …" media). IG inserts these (and suggested reels) in the feed; we skip them
        like ads — a normal user does not engage with the recommendation tail."""
        return self._dominant_has_marker(anchors, "sugg_tops")

    def _incoming_header_ratio(self, anchors: Dict[str, Any]) -> Optional[float]:
        """y/h of the dominant incoming post header = the topmost header on screen. Near 0 means
        the next post is pinned at the top (revealed cleanly); > _LAND_GOOD_MAX means it is
        still low/half-shown (the previous post fills the top — "half-and-half"). None when no
        header is on screen (e.g. a full-screen reel)."""
        on = [y for y in anchors.get("headers", []) if y >= 0]
        if not on:
            return None
        return min(on) / float(self.screen_height)

    def _landing_confidence(self, anchors: Dict[str, Any], land: Optional[float]) -> float:
        """Confidence that ``land`` describes a real, dominant post header."""
        if land is None:
            return 0.0
        confidence = 0.55
        if anchors.get("headers"):
            confidence += 0.15
        if anchors.get("posts"):
            confidence += 0.20
        if anchors.get("on_feed"):
            confidence += 0.05
        headers = anchors.get("headers") or []
        if len(headers) > 1 and headers[1] - headers[0] < 0.18 * self.screen_height:
            confidence -= 0.15
        return min(1.0, max(0.0, confidence))

    def _framing_decision(
        self, anchors: Dict[str, Any], land: Optional[float], context: str
    ) -> Dict[str, Any]:
        """Use session memory when available; pure mixin test hosts keep the legacy fallback."""
        confidence = self._landing_confidence(anchors, land)
        decider = getattr(self, "_decide_post_framing", None)
        if callable(decider):
            return decider(
                land_ratio=land,
                confidence=confidence,
                context=context,
                good_threshold=_LAND_GOOD_MAX,
            )
        needed = land is not None and land > _LAND_GOOD_MAX
        return {
            "context": context,
            "land_ratio": round(land, 3) if land is not None else None,
            "confidence": round(confidence, 3),
            "needed": needed,
            "correct": needed,
            "probability": 1.0 if needed else 0.0,
            "reason": "legacy_fallback",
            "reaction_delay_s": 0.0,
            "target_ratio": _LAND_TARGET if needed else None,
        }

    @staticmethod
    def _advance_settle_s(mode: str, settle_scale: float = 1.0) -> float:
        """The beat left after an advance before the list is read: a flick's coast (0.45-0.70 s), or
        a drag's stop with the finger (0.15-0.30 s), scaled by the session's motor style. The feed
        and the profile's post list wait the same way."""
        low, high = (0.15, 0.30) if mode == "drag" else (0.45, 0.70)
        return random.uniform(low, high) * settle_scale

    def _header_below_list_ratio(self, anchors: Dict[str, Any]) -> Optional[float]:
        """How far below the top of the post list the first post header sits, as a share of the
        screen; None when no header is on screen.

        A profile's post list starts under a fixed title bar (0.104 h on Instagram 410, 0.116 h on
        447): measured from the top of the screen, a header right under that bar read as barely
        framed, and a correction aimed at the screen pushed it under the bar. The header row is the
        anchor the framed-post readers use (`_framed_window`); one scrolled partly under the bar
        reports the top of the list, its visible part, so it reads 0: its post fills the screen."""
        rows = anchors.get("header_rows") or []
        if not rows:
            return None
        list_top = anchors.get("list_top") or 0
        return max(0, min(rows) - list_top) / float(self.screen_height)

    def land_on_post_header(self, max_corrections: int = 1, *, advance_mode: Optional[str] = None,
                            settle_scale: float = 1.0) -> Dict[str, Any]:
        """Evaluate and optionally frame the topmost post of a profile's post list after an advance.

        Reuses the feed's session-aware landing policy (header ratio, perception confidence, and at
        most one precise 1:1 lift drag) without feed-specific ad/recovery behaviour. Moderate
        imperfections may be accepted; severe ones are repaired, always by less than one post pitch
        so the correction cannot skip a post.

        The list is read once the advance has settled: `advance_mode` is the gesture that just moved
        it, and the landing waits the beat the feed leaves after its own advance
        (`_advance_settle_s`); None when the caller already waited. Read earlier, a flick is still
        coasting (0.5-0.8 s after it returned, measured on a Pixel 6a with Instagram 447), and the
        correction computed from that reading lands on a list that has moved on. The header is
        measured from the top of the list (`_header_below_list_ratio`).

        A post taller than the list can be left with its header just above the top, the next
        header still under the bottom: no header on screen, so no post framed. It is first pulled
        back down until its header shows (`_pull_post_header_back`).

        Best-effort + non-destructive: a NO-OP when no post header is detected and no post of a
        list is on screen (a reel, or an unrecognised surface) → it never regresses the caller.
        Returns {framed, corrected, header_pulled_back, land_ratio, framing_decision}, also kept
        as `_last_landing` for the Lab."""
        corrected = False
        if advance_mode is not None:
            time.sleep(self._advance_settle_s(advance_mode, settle_scale))
        anchors = self._read_feed_anchors()
        header_pulled_back = False
        if self._post_shown_without_header(anchors):
            anchors = self._pull_post_header_back(anchors)
            header_pulled_back = bool(anchors.get("header_rows"))
        land = self._header_below_list_ratio(anchors)
        framing_decision = self._framing_decision(anchors, land, "profile_post_header")
        correction_limit = max(0, max_corrections)
        for attempt in range(correction_limit):
            if not framing_decision.get("correct"):
                break
            motor_provider = getattr(self, "_motor_modulation", None)
            motor = (motor_provider("profile_post_framing")
                     if callable(motor_provider)
                     else {"velocity_scale": 1.0, "settle_scale": 1.0})
            reaction = float(framing_decision.get("reaction_delay_s") or 0.0)
            if reaction > 0:
                time.sleep(reaction)
            target_ratio = float(framing_decision.get("target_ratio") or _LAND_TARGET)
            lift_px = (land - target_ratio) * self.screen_height
            if lift_px < _MIN_SMOOTH_CORRECTION_H * self.screen_height:
                framing_decision = {
                    **framing_decision,
                    "correct": False,
                    "reason": "accepted_below_smooth_drag_floor",
                }
                break
            self._long_drag(
                "up", distance_px=lift_px, vel_range=_DRAG_VEL_PXS, guard_start=True,
                velocity_scale=motor["velocity_scale"],
            )
            corrected = True
            time.sleep(random.uniform(0.30, 0.50) * motor["settle_scale"])
            anchors = self._read_feed_anchors()
            land = self._header_below_list_ratio(anchors)
            if (attempt + 1 < correction_limit
                    and land is not None and land > _LAND_GOOD_MAX):
                framing_decision = self._framing_decision(
                    anchors, land, "profile_post_header"
                )
        self._last_landing = {
            "framed": land is not None and land <= _LAND_GOOD_MAX,
            "corrected": corrected,
            "header_pulled_back": header_pulled_back,
            "land_ratio": land,
            "framing_decision": framing_decision,
        }
        return self._last_landing

    @staticmethod
    def _post_shown_without_header(anchors: Dict[str, Any]) -> bool:
        """A post of a list is on screen with no header at all: the list shows a button row (its
        heart) and no header row. The post's header sits above the top of the list, and the next
        post's under its bottom. Never true on the full-screen Reel viewer: it has no list."""
        return (anchors.get("list_top") is not None
                and not anchors.get("header_rows")
                and bool(anchors.get("likes")))

    def _pull_post_header_back(self, anchors: Dict[str, Any]) -> Dict[str, Any]:
        """Pull the list back down until the header of the post on screen shows, as a human does
        to see whose post it is: a short controlled swipe (`_swipe_content_down`, 1:1, no fling),
        a look at the screen, and one more when no header shows yet. Returns the anchors read last.

        The first header to come back is this post's own: the post above ends before it."""
        pulled_px = 0
        for _ in range(_HEADER_PULL_BACKS):
            travel_px = random.uniform(*_HEADER_PULL_BACK_H) * self.screen_height
            self._swipe_content_down(travel_px)
            pulled_px += int(travel_px)
            anchors = self._read_feed_anchors()
            if not self._post_shown_without_header(anchors):
                break
        if anchors.get("header_rows"):
            self.logger.debug(f"📐 post's header pulled back on screen ({pulled_px}px)")
        else:
            self.logger.warning(f"Post's header still off the screen after pulling the list "
                                f"down {pulled_px}px: no post framed")
        return anchors

    # ── ENGINE: advance to the next real post ──────────────────────────────────────

    def _reveal_current_metadata(self, max_scrolls: int = 2) -> int:
        """Scroll a little (gentle, smooth) so the CURRENT post's engagement bar comes into view —
        used on the first post already on screen when we arrive on the feed. Stops as soon as the
        bar is visible (or it's an ad / off-feed). Returns the number of scrolls done."""
        done = 0
        motor_provider = getattr(self, "_motor_modulation", None)
        motor = (motor_provider("feed_metadata_reveal") if callable(motor_provider) else {
            "distance_scale": 1.0,
            "velocity_scale": 1.0,
            "settle_scale": 1.0,
        })
        for _ in range(max_scrolls):
            a = self._read_feed_anchors()
            if (not a.get("on_feed") or self._dominant_is_ad(a)
                    or self._metadata_visible(a)[0]):
                break
            self._strong_flick(
                "up", distance_px=(random.uniform(0.18, 0.26) * self.screen_height
                                   * motor["distance_scale"]),
                vel_range=_FLICK_VEL_PXS, guard_start=True,
                velocity_scale=motor["velocity_scale"],
            )
            done += 1
            time.sleep(random.uniform(0.45, 0.65) * motor["settle_scale"])
        return done

    def scroll_feed_to_next_post(self, max_gestures: int = 3, skip_ads: bool = True,
                                 skip_suggested: bool = True, max_ad_skips: int = 2,
                                 on_ad: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        """ONE decisive human gesture that reveals the next post — never a burst of mini-flicks.

        Why this shape (proven by measuring real Lab dumps + a multi-agent analysis, iteration
        #16): the old code did several small flicks per call, and our "fling" did not actually
        fling — `swipe_points` over an ease-OUT bezier released at low terminal velocity, so the
        feed tracked the finger ~1:1 (measured coast ratio ~1.0) and STOPPED on lift. Result:
        each tiny flick moved ~0.2h of content, so it took ~3 of them to pass one ~0.9h post →
        exactly the "petits à-coups / 3 mini-scrolls per post" the user rejected.

        A human does ONE of two things to bring the next post up, and we reproduce both:
          - **flick** (~85% over time): one quick STRONG flick whose momentum coasts ~one post
            (`_strong_flick` → straight high-velocity `raw.swipe` → real OS fling, coast ~3x).
          - **drag** (~15% over time): keep the finger down and push continuously (`_long_drag` →
            low-level touch path, 1:1 track, lands where the finger stops).
        A per-session style keeps that mix coherent for several posts (brisk, steady, deliberate)
        instead of drawing an independent 85/15 coin flip on every advance.
        The gesture is always ONE decisive advance to the next post — a multi-flick "skim" was
        removed (#27) because it overshot organic posts into the ad/suggestion block and falsely
        tripped feed-exhaustion. Skipping a post WITHOUT reading is `browse_feed.skip_prob`, which
        advances to a REAL next post (no junk overshoot).

        Then ONE settle + dump measures where the incoming post's header landed (`land_ratio`).
        A session-aware policy combines framing severity, perception confidence, current style,
        and recent corrections. It can accept a small imperfection instead of producing a fixed
        gesture/dump/correction loop; a severe half-shown post is always repaired with one precise
        1:1 drag.
        If we land on a Sponsored ad and `skip_ads`, we advance straight past it (smooth) without
        framing/reading it. Off-feed → targeted recovery.

        `on_ad` is called with the current anchors at the ONE moment an ad is both identified
        and still on screen — right before the flick that erases it. This layer stays dumb: it
        reports "an ad, now" and the caller decides whether that is worth anything (the feed
        workflow's opt-in capture). It is called once per ad actually skipped, so a caller
        counting encounters counts them exactly; anything it raises is swallowed, because a
        side effect must never break the crawl it observes.
        Returns {advanced, on_feed, on_reel, mode, land_ratio, corrected, reveal, full_post,
        metadata_visible, is_ad, ads_skipped, surface, gestures, dumps, advance_decision,
        framing_decision}."""
        h = self.screen_height
        dumps = 0
        ads_skipped = 0
        try:
            chooser = getattr(self, "_choose_advance_mode", None)
            if callable(chooser):
                advance_decision = chooser(
                    "feed_post", base_drag_probability=dict(_MODE_WEIGHTS)["drag"]
                )
                mode = advance_decision["mode"]
            else:
                modes = [name for name, _weight in _MODE_WEIGHTS]
                weights = [weight for _name, weight in _MODE_WEIGHTS]
                mode = random.choices(modes, weights=weights)[0]
                advance_decision = {
                    "context": "feed_post",
                    "mode": mode,
                    "style": None,
                    "burst_remaining": 0,
                    "drag_probability": dict(_MODE_WEIGHTS)["drag"],
                }
            distance_scale = float(advance_decision.get("distance_scale", 1.0))
            velocity_scale = float(advance_decision.get("velocity_scale", 1.0))
            settle_scale = float(advance_decision.get("settle_scale", 1.0))
            gestures = 0
            if mode == "drag":
                self._long_drag(
                    "up", distance_px=(random.uniform(*_DRAG_FINGER_H) * h
                                       * distance_scale),
                    vel_range=_DRAG_VEL_PXS, guard_start=True,
                    velocity_scale=velocity_scale,
                )
                gestures = 1
            else:  # flick (default)
                self._strong_flick(
                    "up", distance_px=(random.uniform(*_FLICK_FINGER_H) * h
                                       * distance_scale),
                    vel_range=_FLICK_VEL_PXS, guard_start=True,
                    velocity_scale=velocity_scale,
                )
                gestures = 1
            # let the fling coast settle before measuring (natural glance beat)
            time.sleep(self._advance_settle_s(mode, settle_scale))

            anchors = self._read_feed_anchors()      # single dump: surface check + landing
            dumps += 1
            if not anchors["on_feed"]:                # a mis-tap left the feed → recover (rare)
                anchors, used = self._recover_to_feed(anchors)
                dumps += used

            # ADVANCE TO A REAL, NEW POST — but only a HUMAN number of skips. We flick past anything
            # we don't engage with (Sponsored ADS, SUGGESTED/recommended units) or a gesture that
            # didn't advance (video-stuck). BUT a human does NOT frantically scroll through a whole
            # block of recommendations: a run of 2-3 ads/suggestions between two real posts is normal
            # and we glide past it, but we do NOT mitraille through a wall of them. So we skip at most
            # `max_ad_skips` junk units per gesture; beyond that we stop ON the junk and flag
            # `filler_run` (this single gesture only saw filler). Whether the followed feed is truly
            # EXHAUSTED is a session-level call (`browse_feed` counts consecutive filler runs) — a
            # single block of ads must not end the session, there may be a real post right behind it.
            ref_user = getattr(self, "_last_top_username", None)
            ads_skipped = sugg_skipped = stuck = 0
            filler_run = False
            while anchors["on_feed"]:
                cur_user = anchors["posts"][0][1] if anchors.get("posts") else None
                is_ad = skip_ads and self._dominant_is_ad(anchors)
                is_sugg = skip_suggested and self._dominant_is_suggested(anchors)
                reached_new = cur_user is not None and cur_user != ref_user
                if not is_ad and not is_sugg and (reached_new or ref_user is None):
                    break                              # a real, NEW post we want to read → done
                if is_ad or is_sugg:
                    if ads_skipped + sugg_skipped >= max_ad_skips:
                        filler_run = True              # capped on a block of ads/suggestions
                        break
                    if is_ad:
                        ads_skipped += 1
                        if on_ad is not None:
                            try:
                                on_ad(anchors)
                            except Exception as exc:
                                self.logger.debug(f"on_ad callback failed: {exc}")
                    else:
                        sugg_skipped += 1
                else:                                  # didn't advance (video-stuck) — retry a flick
                    if stuck >= 2:
                        break
                    stuck += 1
                self._strong_flick(
                    "up", distance_px=(random.uniform(*_FLICK_FINGER_H) * h
                                       * distance_scale),
                    vel_range=_FLICK_VEL_PXS, guard_start=True,
                    velocity_scale=velocity_scale,
                )
                time.sleep(random.uniform(0.45, 0.65) * settle_scale)
                anchors = self._read_feed_anchors()
                dumps += 1
                if not anchors["on_feed"]:
                    anchors, used = self._recover_to_feed(anchors)
                    dumps += used

            on_feed = anchors["on_feed"]
            is_ad = on_feed and self._dominant_is_ad(anchors)
            is_sugg = on_feed and skip_suggested and self._dominant_is_suggested(anchors)
            skippable = is_ad or is_sugg               # still ad/suggested only if the cap was hit

            land = self._incoming_header_ratio(anchors)
            corrected = False
            framing_decision = None
            # Decide whether this landing deserves an immediate precise correction. Small framing
            # errors can be accepted; severe ones are always repaired. Skipped for filler units.
            if not skippable and on_feed:
                framing_decision = self._framing_decision(anchors, land, "feed_post")
            if framing_decision and framing_decision.get("correct"):
                reaction = float(framing_decision.get("reaction_delay_s") or 0.0)
                if reaction > 0:
                    time.sleep(reaction)
                target_ratio = float(framing_decision.get("target_ratio") or _LAND_TARGET)
                lift_px = (land - target_ratio) * h
                if lift_px < _MIN_SMOOTH_CORRECTION_H * h:
                    framing_decision = {
                        **framing_decision,
                        "correct": False,
                        "reason": "accepted_below_smooth_drag_floor",
                    }
                else:
                    self._long_drag(
                        "up", distance_px=lift_px, vel_range=_DRAG_VEL_PXS, guard_start=True,
                        velocity_scale=velocity_scale,
                    )
                    corrected = True
                    time.sleep(random.uniform(0.30, 0.50) * settle_scale)
                    anchors = self._read_feed_anchors()
                    dumps += 1
                    land = self._incoming_header_ratio(anchors)

            on_feed = anchors["on_feed"]
            on_reel = on_feed and not anchors["headers"] and anchors.get("video_band") is not None
            is_ad = on_feed and self._dominant_is_ad(anchors)
            is_sugg = on_feed and skip_suggested and self._dominant_is_suggested(anchors)
            skippable = is_ad or is_sugg

            # STOP-ON-METADATA. A post is "fully shown" only when its engagement bar (likes /
            # comments) is on screen — the header only proves a NEW post started. For a tall or
            # video post the bar is still below the fold after framing, so creep up with GENTLE
            # coasting flicks (smooth deceleration to rest, never an abrupt halt) until the bar
            # appears = the whole post has been seen. Capped; skipped for ads/suggested (we leave them).
            meta_vis, like_ratio = self._metadata_visible(anchors)
            reveal = 0
            while on_feed and not on_reel and not skippable and not meta_vis and reveal < 2:
                self._strong_flick(
                    "up", distance_px=(random.uniform(0.20, 0.28) * h
                                       * distance_scale),
                    vel_range=_FLICK_VEL_PXS, guard_start=True,
                    velocity_scale=velocity_scale,
                )
                reveal += 1
                time.sleep(random.uniform(0.45, 0.65) * settle_scale)
                anchors = self._read_feed_anchors()
                dumps += 1
                on_feed = anchors["on_feed"]
                on_reel = on_feed and not anchors["headers"] and anchors.get("video_band") is not None
                is_ad = on_feed and self._dominant_is_ad(anchors)
                is_sugg = on_feed and skip_suggested and self._dominant_is_suggested(anchors)
                skippable = is_ad or is_sugg
                land = self._incoming_header_ratio(anchors)
                meta_vis, like_ratio = self._metadata_visible(anchors)

            new_user = anchors["posts"][0][1] if anchors.get("posts") else None
            advanced = bool(on_feed and new_user is not None
                            and new_user != getattr(self, "_last_top_username", None))
            if on_feed:
                self._last_top_username = new_user
            # filler_run = this gesture only ever saw filler — we hit a block of ads/suggestions and
            # capped the skips, OR we simply ended on an ad/suggested unit. NOT terminal on its own:
            # `browse_feed` decides the feed is exhausted only after several filler runs in a row.
            filler_run = filler_run or (on_feed and skippable)
            # "Post shown in full" = a real (non ad/suggested) post whose engagement bar is visible.
            full_post = bool(on_feed and meta_vis and not skippable)
            self.logger.debug(
                f"📰 feed scroll: mode={mode} flicks={gestures} stuck_retry={stuck} reveal={reveal} "
                f"ads_skipped={ads_skipped} sugg_skipped={sugg_skipped} filler_run={filler_run} land={land} "
                f"style={advance_decision.get('style')} "
                f"burst_left={advance_decision.get('burst_remaining')} "
                f"framing={framing_decision} corrected={corrected} full_post={full_post} "
                f"meta={meta_vis} ad={is_ad} sugg={is_sugg} "
                f"advanced={advanced} on_feed={on_feed} surface={anchors.get('surface')} dumps={dumps}")
            return {"advanced": advanced, "on_feed": on_feed, "on_reel": on_reel, "mode": mode,
                    "land_ratio": round(land, 3) if land is not None else None,
                    "corrected": corrected, "reveal": reveal, "stuck_retry": stuck,
                    "full_post": full_post, "metadata_visible": meta_vis, "is_ad": is_ad,
                    "is_suggested": is_sugg, "filler_run": filler_run,
                    "ads_skipped": ads_skipped, "suggested_skipped": sugg_skipped,
                    "advance_decision": advance_decision,
                    "framing_decision": framing_decision,
                    "like_ratio": round(like_ratio, 3) if like_ratio is not None else None,
                    "surface": anchors.get("surface"), "gestures": gestures, "dumps": dumps}
        except Exception as e:
            self.logger.error(f"scroll_feed_to_next_post failed: {e}")
            return {"advanced": False, "on_feed": False, "on_reel": False, "mode": None,
                    "gestures": 0, "dumps": dumps, "error": str(e)}

    # ── SESSION: a human browsing rhythm over N read posts ─────────────────────────

    def browse_feed(self, steps: int = 6, skip_ads: bool = True,
                    skip_prob: float = 0.12, read_first: bool = True,
                    skip_suggested: bool = True, read_captions: bool = True,
                    browse_carousels: bool = True) -> Dict[str, Any]:
        """A human feed-browsing session over `steps` READ posts.

        First, the post ALREADY on screen when we arrive (e.g. just opened the feed) is fully
        visible — a human reads it (or skips) before scrolling on. If `read_first`, we read it in
        place (revealing its metadata first if needed); if it's an ad/suggested we just move on.

        Then, for each remaining post: advance to the next post (stopping smoothly once its
        engagement bar is in view — `scroll_feed_to_next_post`, which also SKIPS ads/suggestions)
        and take a reading pause (carousel + caption + dwell, long-tailed, never constant). Now and
        then (`skip_prob`) we skim past 1-2 posts without reading them, like a human; the advances
        coast and settle smoothly so even a skip ends on a cleanly framed post, never a brutal stop.

        `skip_ads`/`skip_suggested` toggle skipping Sponsored ads / Suggested units; `read_captions`/
        `browse_carousels` toggle the intelligent reading during each pause — all four are bot-user
        options surfaced as Lab scenario controls.

        Stops early if pushed off-feed and unrecoverable. Returns
        {steps, off_feed, reached_tail, pauses_s, ads_skipped, suggested_skipped, skipped_posts}."""
        done = 0
        off_feed = False
        pauses: List[float] = []
        ads_skipped = 0
        sugg_skipped = 0
        skipped_posts = 0

        # The post already on screen: read it in place (only if it is a real post — not an ad /
        # suggested unit, which we never engage with).
        if read_first:
            cur = self._read_feed_anchors()
            real = (cur.get("on_feed") and not self._dominant_is_ad(cur)
                    and not (skip_suggested and self._dominant_is_suggested(cur)))
            if real:
                if not self._metadata_visible(cur)[0]:
                    self._reveal_current_metadata()          # scroll a little to see it whole
                pauses.append(round(self.human_reading_pause(
                    read_captions=read_captions, browse_carousels=browse_carousels), 1))
                done += 1

        guard = 0
        reached_tail = False
        filler_runs = 0                  # consecutive gestures that saw only ads/suggestions
        max_iters = max(1, steps) * 3 + 6
        while done < max(1, steps) and guard < max_iters:
            guard += 1
            res = self.scroll_feed_to_next_post(skip_ads=skip_ads, skip_suggested=skip_suggested)
            ads_skipped += res.get("ads_skipped", 0)
            sugg_skipped += res.get("suggested_skipped", 0)
            if not res.get("on_feed"):
                off_feed = True
                break
            if res.get("filler_run"):     # only ads/suggestions this gesture — glide past, don't read
                filler_runs += 1          # a 2-3 ad block is normal; a WALL of them = feed exhausted
                if filler_runs >= _TAIL_FILLER_RUNS:
                    reached_tail = True    # caught up — a human stops here, no frantic scrolling
                    break
                continue                   # try once more: a real post may sit right behind the block
            filler_runs = 0                # reached a real post → reset the exhaustion counter
            if random.random() < skip_prob:          # a human occasionally skips ONE post (no reading)
                r2 = self.scroll_feed_to_next_post(skip_ads=skip_ads, skip_suggested=skip_suggested)
                ads_skipped += r2.get("ads_skipped", 0)
                sugg_skipped += r2.get("suggested_skipped", 0)
                if not r2.get("on_feed"):
                    off_feed = True
                    break
                if r2.get("filler_run"):
                    filler_runs += 1
                    if filler_runs >= _TAIL_FILLER_RUNS:
                        reached_tail = True
                        break
                    continue               # skipped onto a junk block — advance again, don't read it
                filler_runs = 0
                skipped_posts += 1
            pauses.append(round(self.human_reading_pause(                 # read THIS post
                read_captions=read_captions, browse_carousels=browse_carousels), 1))
            done += 1
        self.logger.debug(f"📰 browse_feed: read={done} off_feed={off_feed} reached_tail={reached_tail} "
                          f"ads_skipped={ads_skipped} "
                          f"sugg_skipped={sugg_skipped} skipped={skipped_posts} pauses={pauses}")
        return {"steps": done, "off_feed": off_feed, "reached_tail": reached_tail, "pauses_s": pauses,
                "ads_skipped": ads_skipped, "suggested_skipped": sugg_skipped,
                "skipped_posts": skipped_posts}
