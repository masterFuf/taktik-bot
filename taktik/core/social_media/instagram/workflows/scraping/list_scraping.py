"""List scraping, hashtag scraping, and post URL scraping for the Scraping workflow."""

import time
from datetime import datetime

from taktik.core.social_media.instagram.workflows.scraping.outcome import scraping_outcome
from taktik.core.ai.spend import AI_SPEND_PROFILE
from taktik.core.shared.filtering.profile_filters import UNREAD_COUNTER_CRITERIA
from typing import Callable, Dict, Any, List, Optional
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn

from taktik.core.contract.shared import PROFILE_NAVIGATION_FAILED, PROFILE_NOT_FOUND, PROFILE_SEARCH_SLOW
from taktik.core.social_media.instagram.actions.atomic.navigation.search_results import ProfileNavigationFailure
from taktik.core.social_media.instagram.actions.base.ipc import IPCEmitter
from taktik.core.shared.actions.utils import ActionUtils
from taktik.core.shared.behavior.tap import tap_element_human
from taktik.core.shared.device.network_probe import measure_network_baseline
from taktik.core.shared.vision import capture_non_blank
from taktik.core.shared.vision.capture import crop_jpeg_data_url
from taktik.core.social_media.instagram.workflows.common.post_navigation import open_likers_list
from taktik.core.social_media.instagram.workflows.scraping.list_strategy import (
    ListScrapingStrategy,
    make_followers_strategy,
    make_commenters_strategy,
    make_likers_strategy,
)
from taktik.core.social_media.instagram.workflows.scraping.deep_qualify import DeepQualifyMixin
from taktik.core.social_media.instagram.workflows.scraping.reactions import reactions_of_list
from taktik.core.social_media.instagram.workflows.scraping.persistence import SCRAPED_PROFILE_FIELDS, post_session_type

console = Console()

#: What a profile visit reads into the scraped profile: the fields the base keeps, the linked
#: accounts and the picture.
ENRICHED_PROFILE_FIELDS = SCRAPED_PROFILE_FIELDS + ('linked_accounts', 'profile_pic_base64')


# The one skip reason that describes the ACCOUNT rather than a choice made about it: the profile
# could not be opened at all (deleted, renamed or banned). Named once so the workflow and the marker
# cannot drift apart. Each reason below is a code of the app's table of skip reasons, never words.
UNREACHABLE_REASON = 'profile_unreachable'

# The reasons that mark the profile unreachable: the one above, and an account the answered
# search lists nowhere (`not_found`, the code the app's table says « Compte introuvable »).
MARKED_UNREACHABLE_REASONS = (UNREACHABLE_REASON, PROFILE_NOT_FOUND)

# A profile we could not open on a phone that has no proven network: it says nothing about the
# account. Without network Instagram opens a profile blank, with no handle, and writes
# « Utilisateur(ice) introuvable » on it, the words it shows for an account that does not exist.
NOT_OPENED_OFFLINE_REASON = 'profile_not_opened_offline'

# The profile page gave nothing to read: the screen had not loaded. A code of the app's table of
# skip reasons, never a sentence in English.
PROFILE_READ_EMPTY_REASON = 'profile_read_empty'

# The profile on screen is not the one the row named: the tap landed on another row. Its numbers
# belong to that other account and are neither filtered nor saved under this name.
OTHER_PROFILE_REASON = 'other_profile_on_screen'


def say_source_not_opened(nav_actions: Any, logger: Any, target: str) -> str:
    """A source account `nav_actions.navigate_to_profile` could not open, told to the app as a
    profile left out with the search's code (`not_found`, `search_slow`, else `navigation_failed`):
    an account that does not exist and a search that had no time to load are not the same news.
    Returns the code."""
    failure = getattr(nav_actions, 'last_profile_navigation_failure', None)
    code = failure.unopened_code if isinstance(failure, ProfileNavigationFailure) else PROFILE_NAVIGATION_FAILED
    logger.warning(f"Failed to navigate to @{target} ({code})")
    IPCEmitter.emit_profile_skipped(target, code)
    return code


class ReadingAvatars:
    """The profile pictures of the rows of one reading of a list, for a scrape that opens no
    profile: one screenshot for the whole screen, taken at the first row that needs it, each row's
    picture cropped from it at the bounds its reading paired (`avatar_bounds`)."""

    def __init__(self, device: Any, logger: Any):
        self._device = device
        self._logger = logger
        self._screenshot = None
        self._taken = False

    def picture_of(self, row: Dict[str, Any]) -> Optional[str]:
        """The JPEG data URL of `row`'s picture, None when the row has no picture bounds or the
        screen could not be captured (said once per reading)."""
        bounds = row.get('avatar_bounds')
        if not bounds:
            return None
        if not self._taken:
            self._taken = True
            self._screenshot = capture_non_blank(self._device)
            if self._screenshot is None:
                self._logger.warning("The list's screenshot came back blank: its rows are kept without picture")
        if self._screenshot is None:
            return None
        return crop_jpeg_data_url(self._screenshot, bounds)


def _read_nothing(profile_data: Dict[str, Any]) -> bool:
    """True when the profile page yielded no fact at all — the screen was not there to be read.

    Every counter at zero AND no name AND no bio. Unanimity is the point: a real account can have
    no posts, or no followers, or no bio, but not all of them at once with no display name either.
    Anything short of unanimity would start dropping real, empty-looking accounts.

    A private account is NOT this case — it still reports its counters and its name — so the guard
    does not silently swallow the profiles `skipPrivateProfiles` is meant to arbitrate.
    """
    counters = (
        profile_data.get('followers_count') or 0,
        profile_data.get('following_count') or 0,
        profile_data.get('posts_count') or 0,
    )
    if any(counters):
        return False
    return not (profile_data.get('full_name') or '').strip() and not (profile_data.get('biography') or '').strip()


class ScrapingListMixin(DeepQualifyMixin):
    """Mixin: generic list scraping, hashtag scraping, post URL scraping."""

    # Set by `ScrapingWorkflow.__init__`, the class that composes this mixin.
    config: Dict[str, Any]
    device: Any
    nav_actions: Any
    profile_manager: Any
    _local_db: Callable[[], Any]

    def _has_profile_filters(self) -> bool:
        """True when the operator asked for ANY profile filter.

        Used to decide what to do with a profile whose enrichment failed: without enriched data
        no filter can be evaluated, so the profile was saved (and deep-qualified, i.e. PAID for)
        unchecked — silently violating the operator's criteria. When filters are on, an
        unverifiable profile is skipped instead; when none are set, nothing changes.
        """
        if any(self.config.get(key) is not None
               for key in ('minFollowers', 'maxFollowers', 'minFollowing', 'maxFollowing', 'minPosts')):
            return True
        return bool(self.config.get('requireProfilePicture')) or bool(self.config.get('skipPrivateProfiles', True))

    def _capture_profile_on_screen(
        self,
        username: str,
        profile_data: Dict[str, Any],
        profile_preexisted: bool = False,
        deep_qualify: bool = False,
        deep_qualify_max_following: int = 30,
        navigate: bool = False,
    ) -> Optional[str]:
        """Read, qualify and screenshot the profile we are standing on. Fills `profile_data`.

        Returns the reason to skip this profile, or None to keep it. Navigation is the CALLER's
        business: the list scrape tapped a row and must go back to it afterwards, while a scrape
        driven by a list of usernames navigates here itself (`navigate=True`) and has nowhere to
        return to. Everything in between is identical, which is why it lives here once.
        """
        # Visiting the profile already reads followers/posts/bio/website/category — everything the
        # filters and AI qualification need. The `enrich` flag ONLY adds the "About this account"
        # navigation (country/city, date joined), a separate, slower screen whose back-press can
        # overshoot. It is opt-in (fetchLocation, default off): most scrapes want the profile, not
        # the location, and paying that navigation on every profile is both slow and a source of
        # navigation bugs. emit_ipc=False / save_to_db=False: the caller owns the IPC + save.
        enriched_data = self.profile_manager.get_complete_profile_info(
            username=username,
            navigate_if_needed=navigate,
            enrich=bool(self.config.get('fetchLocation', False)),
            emit_ipc=False,
            save_to_db=False
        )

        shown = (enriched_data or {}).get('username')
        if shown and shown.lower() != username.lower():
            self.logger.warning(f"⏭ @{username}: the profile on screen is @{shown} — nothing recorded under @{username}")
            return OTHER_PROFILE_REASON

        if enriched_data:
            # What the visit read, and only that: a key it did not return (or returned as None)
            # stays absent, never 0, false or empty (see `scraped_profile_row`).
            for key in ENRICHED_PROFILE_FIELDS:
                if enriched_data.get(key) is not None:
                    profile_data[key] = enriched_data[key]

            self.logger.debug(f"✅ Enriched @{username}: {profile_data.get('followers_count')} followers, category={profile_data.get('business_category')}")
            # Re-emit the visit with complete profile stats immediately, so the desktop live card
            # updates before deep qualify starts.
            IPCEmitter.emit_scraping_profile_visit(username, profile_data)
        else:
            self.logger.warning(f"Could not get profile info for @{username}")
            # We navigated here ourselves and never arrived: the profile could not be OPENED.
            # On a list of profiles saved months ago that is the ordinary case, not an anomaly —
            # accounts get deleted, banned, or renamed, and the search then matches nobody. Saying
            # so plainly is what lets an operator find those rows again and decide what to do with
            # them; the generic "read empty" below would blame the screen for an account that is
            # simply gone.
            # Unless the phone has no network: then the profile opened blank, and the same words
            # say nothing about the account (phone session of 2026-10-24).
            if navigate:
                return self._unopened_reason()

        # The page gave us NOTHING — do not qualify a profile we never read.
        #
        # `get_complete_profile_info` returns a dict even when the screen was not there to be read:
        # every field comes back at its default, so `enriched_data` is truthy and the run carries on
        # as if it had a profile. Measured on the 2026-08-27 run: 36 profiles saved with 0 followers,
        # 0 posts, no name and no bio — and every one of them qualified anyway, by the username
        # alone, with an average confidence of 0.95. They now hold an invented niche, which is
        # exactly the damage a re-qualification pass is meant to repair.
        #
        # The test is deliberately unanimous: a real account can have 0 posts, or 0 followers, but
        # not all of that AND no display name AND no bio at once. Returning a reason (rather than
        # skipping silently) puts the profile in `filtered_profiles` where the funnel can see it.
        if _read_nothing(profile_data):
            self.logger.warning(f"⏭ @{username}: profile page read empty — not qualifying")
            return PROFILE_READ_EMPTY_REASON

        # No enriched data => the filters cannot be evaluated. Saving (and deep-qualifying, which
        # costs AI credits) a profile we could not check would silently break the operator's
        # criteria, so skip it — but only when filters were actually requested.
        if enriched_data:
            filter_reason = self._get_profile_filter_reason(profile_data)
        elif self._has_profile_filters():
            filter_reason = 'filters_unchecked'
        else:
            filter_reason = None
        if filter_reason:
            return filter_reason

        # Deep qualify: open following list, collect usernames, cross-ref DB. Runs while still on
        # the profile page, BEFORE taking the screenshot. Skip if the account is private — the
        # following list is inaccessible and attempting to open it desynchronises navigation.
        if deep_qualify:
            if profile_data.get('is_private'):
                self.logger.debug(f"⏭ @{username}: private account — skipping deep qualify")
            else:
                _dq = self._deep_qualify_collect(
                    username=username,
                    max_following=deep_qualify_max_following,
                )
                profile_data.update(_dq)

        # Capture screenshot for AI vision analysis (while still on profile page).
        # Skip if ai_rescrape_mode = 'stats_only' and the profile was already visited.
        _ai_rescrape_mode = self.config.get('ai_rescrape_mode', 'full')
        _skip_ai_for_existing = _ai_rescrape_mode == 'stats_only' and profile_preexisted
        if getattr(self, '_ai_service', None) and not _skip_ai_for_existing:
            try:
                import tempfile as _tempfile, os as _os2
                # A device hands back a valid, entirely BLACK image when the surface was not
                # composed at the moment of the grab, and nothing downstream can tell it from a
                # real screen. `capture_non_blank` retries once and returns None rather than a
                # black frame: the AI then takes the text path instead of describing a void with
                # a confidence of 0.95. See shared/vision/capture.py.
                _image = capture_non_blank(self.device)
                if _image is None:
                    self.logger.warning(f"@{username}: screenshot came back blank — AI runs without vision")
                else:
                    _tmp_dir = _os2.path.join(_tempfile.gettempdir(), 'taktik_ai')
                    _os2.makedirs(_tmp_dir, exist_ok=True)
                    _screenshot_path = _os2.path.join(_tmp_dir, f'profile_{username}.png')
                    _image.save(_screenshot_path, format='PNG')
                    profile_data['_screenshot_path'] = _screenshot_path
            except Exception as _e:
                self.logger.debug(f"AI screenshot capture failed for @{username}: {_e}")

        return None

    def _unopened_reason(self) -> str:
        """Why a profile this scrape navigated to was not opened. The search says it when it can:
        an account its answer lists nowhere (`not_found`: marked unreachable, the answer proves the
        network), a search still loading (`search_slow`: nothing is known of the account, nothing
        marked). Any other failure keeps the rule of the phone's network."""
        navigation = getattr(self.profile_manager, 'nav_actions', None)
        failure = getattr(navigation, 'last_profile_navigation_failure', None)
        if isinstance(failure, ProfileNavigationFailure):
            if failure.account_not_found:
                return PROFILE_NOT_FOUND
            if failure.search_slow:
                self.logger.warning("The search did not load in time (network): the profile is not marked unreachable")
                return PROFILE_SEARCH_SLOW
        return UNREACHABLE_REASON if self._phone_network_proven() else NOT_OPENED_OFFLINE_REASON

    def _phone_network_proven(self) -> bool:
        """True when the phone's ping reaches the Internet, the one condition under which a profile
        that did not open is a fact about the account. Measured once per profile not opened, by the
        probe of the run's network door (`measure_network_baseline`): no route, or a measure that
        cannot be read, is no proof, and the profile is not marked."""
        device_id = getattr(getattr(self, 'device_manager', None), 'device_id', None)
        if not device_id:
            self.logger.warning("No device serial: the phone's network is not proven, nothing marked unreachable")
            return False
        measure = measure_network_baseline(device_id)
        if measure is None:
            self.logger.warning(f"The network of {device_id} could not be measured: nothing marked unreachable")
            return False
        if measure.get('unreachable'):
            self.logger.warning(f"{device_id} has no route to the Internet: the profile was not opened, "
                                f"nothing says the account is gone")
            return False
        return True

    def _profile_has_picture(self, username: str) -> bool:
        """A picture is already kept for this profile: the row's, smaller and maybe not yet loaded
        (a grey silhouette), never replaces it. When the base cannot say, nothing is replaced."""
        try:
            return self._local_db().profile_has_picture(username)
        except Exception as exc:
            self.logger.warning(f"Could not read whether @{username} has a picture ({exc}): its row picture is not sent")
            return True

    def _mark_unreachable(self, username: str) -> None:
        """Best effort: a failed mark must never end the run it was meant to describe."""
        try:
            self._local_db().mark_profile_unreachable(username)
        except Exception as exc:
            self.logger.debug(f"Could not mark @{username} unreachable: {exc}")

    def _clear_unreachable(self, username: str) -> None:
        """The profile answered — drop any mark it was carrying."""
        try:
            self._local_db().clear_profile_unreachable(username)
        except Exception as exc:
            self.logger.debug(f"Could not clear unreachable mark for @{username}: {exc}")

    def _is_run_account(self, username: Optional[str]) -> bool:
        """Is `username` the account the run acts as (`account_username`, filled by the host)? Its row
        and its name are no profile to harvest. The comparison of the Feed and the Hashtag; a run that
        does not know its account passes nobody."""
        return ActionUtils.same_username(username, self.config.get('account_username'))

    def _scrape_usernames(self, usernames: List[str], source_name: str = 'usernames') -> List[Dict[str, Any]]:
        """Qualify an explicit list of profiles: go to each one, read it, move on.

        No source screen and no list to walk: the operator already knows who they want. Everything
        per profile — enrichment, filters, deep qualify, AI screenshot, save — is the SAME code the
        list scrape runs (`_capture_profile_on_screen`), so a profile qualified this way is
        indistinguishable from one qualified any other way.

        Written for a concrete case: followers won by outreach done by hand, whom we know by name
        and know nothing else about. There is no list on screen holding them together.
        """
        scraped: List[Dict[str, Any]] = []
        rescrape_after_days: int | None = self.config.get('rescrape_after_days')
        deep_qualify = bool(self.config.get('deep_qualify', False))
        deep_qualify_max_following = int(self.config.get('deep_qualify_max_following', 30))

        _dedup_db = None
        if rescrape_after_days != 0:
            try:
                _dedup_db = self._local_db()
            except Exception as _e:
                self.logger.warning(f"Could not initialize dedup DB: {_e}")

        targets = []
        seen = set()
        for raw in usernames or []:
            name = str(raw or '').strip().lstrip('@').lower()
            if self._is_run_account(name):
                self.logger.info(f"⏭️ Skipping own account @{name}")
                continue
            if name and name not in seen:
                seen.add(name)
                targets.append(name)

        console.print(f"\n[cyan]🔍 Qualifying {len(targets)} profile(s) by username...[/cyan]")

        for index, username in enumerate(targets, start=1):
            if not self._should_continue():
                self.logger.info("Stop requested — ending username qualification")
                break

            profile_preexisted = False
            if _dedup_db is not None:
                try:
                    if self._already_in_db(_dedup_db, username, rescrape_after_days, opens_profiles=True):
                        self._say_already_in_db(username, rescrape_after_days)
                        continue
                    profile_preexisted = _dedup_db.profile_visited_in_db(username, days=None)
                except Exception as _dedup_err:
                    self.logger.debug(f"Dedup check failed for @{username}: {_dedup_err}")

            profile_data = {
                'username': username,
                'source_type': 'USERNAME_LIST',
                'source_name': source_name,
                'scraped_at': datetime.now().isoformat(),
            }
            IPCEmitter.emit_scraping_profile_visit(username, profile_data)

            try:
                filter_reason = self._capture_profile_on_screen(
                    username=username,
                    profile_data=profile_data,
                    profile_preexisted=profile_preexisted,
                    deep_qualify=deep_qualify,
                    deep_qualify_max_following=deep_qualify_max_following,
                    navigate=True,
                )
            except Exception as e:
                self.logger.warning(f"Failed to qualify @{username}: {e}")
                IPCEmitter.emit_profile_skipped(username, PROFILE_NAVIGATION_FAILED)
                continue

            if filter_reason:
                self.logger.info(f"⏭️  @{username} — skipped ({filter_reason})")
                IPCEmitter.emit_profile_skipped(username, filter_reason)
                # A profile we could not OPEN is a fact about the account, not about this run:
                # record it so it stops being queued, and so a later purge has something to read.
                # Every other reason is a filter decision — the profile is alive and was simply
                # not wanted this time, which must never mark it as gone.
                if filter_reason in MARKED_UNREACHABLE_REASONS:
                    self._mark_unreachable(username)
                continue

            self._clear_unreachable(username)
            scraped.append(profile_data)
            self.scraped_profiles.append(profile_data)
            profile_id = self._save_profile_immediately(profile_data)

            _pic_b64 = profile_data.pop('profile_pic_base64', None)
            IPCEmitter.emit_profile_captured(username, profile_data, profile_pic_base64=_pic_b64)

            if profile_id and getattr(self, '_ai_service', None) and not profile_data.get('is_private', False):
                self._qualify_profile_ai(profile_data, profile_id)

            console.print(f"[green]  {index}/{len(targets)} @{username}[/green]")

        return scraped

    def _back_to_list(self, strategy: ListScrapingStrategy) -> None:
        """Return to the list we came from — Instagram can push extra screens on top."""
        for _back_attempt in range(5):
            self.device.press("back")
            time.sleep(1.2)
            if strategy.is_on_list():
                if _back_attempt > 0:
                    self.logger.debug(f"✅ Back on list after {_back_attempt + 1} press(es)")
                return
            self.logger.debug(f"⚠️ Not on target list after {_back_attempt + 1} back press(es), retrying...")
        self.logger.warning("⚠️ Could not return to target list after 5 back presses")

    def _already_in_db(self, db: Any, username: str, rescrape_after_days: Any, opens_profiles: bool) -> bool:
        """Does the base already hold what this run comes for?

        A run that opens profiles comes for their page: a row holding a handle only (the author of a
        post liked in the Feed, a name read in a list) is still to visit, or the setting's default
        ("never re-scrape") leaves it empty for good. A run that only collects names comes for the
        name, which that row already holds.
        """
        if opens_profiles:
            return db.profile_visited_in_db(username, days=rescrape_after_days)
        return db.profile_exists_in_db(username, days=rescrape_after_days)

    def _say_already_in_db(self, username: str, rescrape_after_days: Any) -> None:
        """A profile the base knows: the app words the code, and its days when the run re-reads old ones."""
        days = str(rescrape_after_days) if rescrape_after_days else None
        self.logger.info(f"⏭️  @{username} — skipped (in the base{f', younger than {days} days' if days else ''})")
        IPCEmitter.emit_profile_skipped(username, "already_in_db", detail=days)

    def _get_profile_filter_reason(self, profile: Dict[str, Any]) -> Optional[str]:
        """The code of the first filter a profile fails, else None. Codes, never words: the app phrases
        each one (`lib/instagram/skipReasons.ts`), the counters' with the automation's categories."""
        min_followers = self.config.get('minFollowers')
        max_followers = self.config.get('maxFollowers')
        min_following = self.config.get('minFollowing')
        max_following = self.config.get('maxFollowing')
        min_posts = self.config.get('minPosts')
        require_profile_picture = bool(self.config.get('requireProfilePicture', False))
        skip_private_profiles = bool(self.config.get('skipPrivateProfiles', True))

        is_private = bool(profile.get('is_private', False))
        has_profile_picture = bool(profile.get('profile_pic_base64'))

        if skip_private_profiles and is_private:
            return 'private'
        # A counter not read (None) cannot be checked against a bound set on it: the same codes as
        # the automation's filter (`UNREAD_COUNTER_CRITERIA`), never « followers < n ».
        bounds = {'followers_count': (min_followers, max_followers),
                  'following_count': (min_following, max_following), 'posts_count': (min_posts,)}
        for key, _names, code in UNREAD_COUNTER_CRITERIA:
            if profile.get(key) is None and any(bounds[key]):
                return code
        followers_count = int(profile.get('followers_count') or 0)
        following_count = int(profile.get('following_count') or 0)
        posts_count = int(profile.get('posts_count') or 0)
        if min_followers is not None and followers_count < int(min_followers):
            return 'low_followers'
        if max_followers is not None and followers_count > int(max_followers):
            return 'high_followers'
        if min_following is not None and following_count < int(min_following):
            return 'low_following'
        if max_following is not None and following_count > int(max_following):
            return 'high_following'
        if min_posts is not None and posts_count < int(min_posts):
            return 'few_posts'
        if require_profile_picture and not has_profile_picture:
            return 'no_profile_picture'
        return None

    def _scrape_list(self, max_count: int, source_type: str, source_name: str,
                      total_available: Optional[int] = None, enrich_on_the_fly: bool = False,
                      source_post_url: str = None,
                      strategy: ListScrapingStrategy = None,
                      post_author: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Scrape usernames from a visible list (followers, following, likers, commenters).

        The traversal logic — dedup, click-to-enrich, AI qualification, back-to-list
        retry, scroll-and-detect-end — is shared. UI specifics (how to enumerate
        visible rows, how to scroll, which popup we're on) are injected via
        `strategy` (see ``list_strategy.py``).

        Args:
            max_count: Maximum profiles to scrape
            source_type: Type of source (FOLLOWER, FOLLOWING, LIKER, POST_COMMENTER, etc.)
            source_name: Name of the source (target username, hashtag, etc.)
            total_available: Total profiles available (for accurate progress display)
            enrich_on_the_fly: If True, click on each profile to get detailed info
            source_post_url: Optional Instagram post URL from which these profiles are scraped
                             (used for likers/commenters from hashtag posts — enables dedup on next run).
            strategy: ListScrapingStrategy implementing the UI-specific extraction.
                      Defaults to ``make_followers_strategy(self)`` for backward compat
                      (followers / following).
            post_author: Who the post is by, for the reactions its likers and commenters are told as.

        Returns:
            List of scraped profile data

        The list ends where the strategy's `end_detector` says: it hears the usernames SHOWN by the
        first reading and by each reading that follows a scroll, kept or skipped. The readings of a
        screen nothing scrolled (after a profile, after "See more") say nothing about the end
        (journal IG-FEED-031).
        """
        if strategy is None:
            strategy = make_followers_strategy(self)
        scraped = []
        reactions = reactions_of_list(strategy.reaction, source_post_url, post_author, strategy.read_texts,
                                      self._is_run_account)
        list_end = strategy.end_detector()
        reading_follows_scroll = True  # the first reading: the page the next scroll is measured on
        scrolls_made = 0
        seen_usernames = set()

        # Dedup: skip profiles already known in DB — checked directly per username (`_already_in_db`:
        # known means visited for a run that opens profiles, stored for one that collects names).
        # - rescrape_after_days = None (default)  → skip ALL known profiles
        # - rescrape_after_days = N > 0           → skip only profiles created within N days
        # - rescrape_after_days = 0               → disabled (always re-scrape)
        rescrape_after_days: int | None = self.config.get('rescrape_after_days')
        _dedup_db = None
        if rescrape_after_days == 0:
            self.logger.info("🔄 Dedup disabled — always re-scrape mode")
        else:
            try:
                _dedup_db = self._local_db()
                if rescrape_after_days:
                    self.logger.info(
                        f"🔍 Dedup active (window {rescrape_after_days}d): "
                        f"profiles created < {rescrape_after_days}d ago will be skipped [db: {_dedup_db.db_path}]"
                    )
                else:
                    self.logger.info(
                        f"🔍 Dedup active (all known): existing profiles will be skipped [db: {_dedup_db.db_path}]"
                    )
            except Exception as _e:
                self.logger.warning(f"Could not initialize dedup DB: {_e}")
        consecutive_empty_visible = 0# Count consecutive scans returning 0 elements
        max_consecutive_empty = 3  # After this many, check if still on followers list

        # Deep qualify: open following list per profile + DB cross-reference
        deep_qualify: bool = bool(self.config.get('deep_qualify', False)) and enrich_on_the_fly
        deep_qualify_max_following: int = int(self.config.get('deep_qualify_max_following', 30))
        if deep_qualify:
            self.logger.info(
                f"🔬 Deep qualify ON — will collect up to {deep_qualify_max_following} "
                "followings per profile and cross-reference DB"
            )
        
        # Use actual available count for progress bar if provided
        progress_total = min(max_count, total_available) if total_available else max_count
        
        # Description for progress bar
        action_desc = "Scraping enrichi" if enrich_on_the_fly else "Scraping"
        
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=console
        ) as progress:
            # Show realistic progress info
            task = progress.add_task(
                f"[cyan]Scraping {source_type.lower()} (0/{progress_total:,})...", 
                total=progress_total
            )
            
            suggestions_check_count = 0  # Count consecutive suggestions detections
            min_profiles_before_suggestions_check = 50  # Don't check suggestions until we have some profiles
            
            while len(scraped) < max_count and self._should_continue():
                # Only check suggestions section after collecting some profiles
                # This prevents false positives when suggestions are visible but we haven't scrolled yet
                if strategy.enable_suggestions_check and len(scraped) >= min_profiles_before_suggestions_check:
                    if strategy.is_in_suggestions():
                        suggestions_check_count += 1
                        # Require 2 consecutive detections to confirm we're really in suggestions
                        if suggestions_check_count >= 2:
                            self.logger.info("📋 Reached suggestions section - end of real followers list")
                            progress.update(
                                task,
                                description=f"[green]Completed {source_type.lower()} ({len(scraped):,}/{len(scraped):,}) - end of list[/green]"
                            )
                            break
                    else:
                        suggestions_check_count = 0  # Reset if not in suggestions
                
                # Get visible usernames
                visible = strategy.get_visible()
                # Without a visit, the row's picture is the only one this run sees.
                avatars = None if enrich_on_the_fly else ReadingAvatars(self.device, self.logger)

                if reactions is not None:
                    # Before the known people are left aside: their reaction counts as any other.
                    reactions.hear([f.get('username') for f in visible], new_screen=reading_follows_scroll)

                if reading_follows_scroll:
                    reading_follows_scroll = False
                    list_end.notify_new_page([f.get('username') for f in visible if f.get('username')])
                    end_reason = list_end.end_reason()
                    if end_reason is not None:
                        self.logger.info(f"🏁 End of the list after {scrolls_made} scroll(s), {end_reason}")
                        break

                if not visible:
                    consecutive_empty_visible += 1

                    # After a few consecutive empty scans, verify we're still on the
                    # list. If not (e.g. bot got stuck on a profile's posts grid after
                    # a failed back-navigation), attempt recovery.
                    if consecutive_empty_visible >= max_consecutive_empty:
                        if not strategy.is_on_list():
                            self.logger.warning(
                                f"⚠️ {consecutive_empty_visible} consecutive empty scans and not on "
                                f"target list — attempting recovery"
                            )
                            recovered = False
                            for _attempt in range(5):
                                self.device.press("back")
                                time.sleep(1.2)
                                if strategy.is_on_list():
                                    self.logger.info(f"✅ Recovered to target list after {_attempt + 1} back press(es)")
                                    consecutive_empty_visible = 0
                                    recovered = True
                                    break
                            if not recovered:
                                self.logger.error("❌ Could not recover to target list — stopping scraping")
                                break
                        else:
                            # We ARE on the list but it shows no row: the end detector counts
                            # those readings and ends the list.
                            consecutive_empty_visible = 0

                    # Try scrolling - wait for Instagram to load
                    strategy.scroll_down()
                    scrolls_made += 1
                    reading_follows_scroll = True
                    time.sleep(1.5)
                    continue

                # Successful scan — reset the empty-visible counter
                consecutive_empty_visible = 0

                new_count = 0
                new_visible_count = 0  # new usernames seen (including dedup-skipped) — used for end-of-list detection
                for follower in visible:
                    username = follower.get('username')
                    element = follower.get('element')
                    if not username or username in seen_usernames:
                        continue
                    
                    seen_usernames.add(username)
                    new_visible_count += 1  # counts even if dedup-skipped

                    if self._is_run_account(username):
                        self.logger.info(f"⏭️ Skipping own account @{username}")
                        continue

                    # Skip profiles already scraped within the rescrape window — direct DB check
                    # Also track whether the profile pre-existed (used for ai_rescrape_mode below)
                    _profile_preexisted = False
                    if _dedup_db is not None:
                        try:
                            if self._already_in_db(_dedup_db, username, rescrape_after_days, opens_profiles=enrich_on_the_fly):
                                self._say_already_in_db(username, rescrape_after_days)
                                continue
                            # Profile passed dedup: was it visited before (for AI rescrape mode)? A
                            # handle alone holds nothing `stats_only` could keep.
                            _profile_preexisted = _dedup_db.profile_visited_in_db(username, days=None)
                        except Exception as _dedup_err:
                            self.logger.debug(f"Dedup check failed for @{username}: {_dedup_err}")

                    profile_data = {
                        'username': username,
                        'source_type': source_type,
                        'source_name': source_name,
                        'scraped_at': datetime.now().isoformat()
                    }

                    # Emit visit event BEFORE clicking — card shows up in Agent panel immediately
                    IPCEmitter.emit_scraping_profile_visit(username, profile_data)

                    # If enriching on the fly, click on profile to get details: a humanized tap
                    # within the row's bounds (anti-detection), the most frequent tap of the
                    # scrape; self.device is the raw u2 device here, so go through the shared
                    # helper. A row read on a photo of the screen carries no device (no
                    # `.click()`): when the tap fails nothing moved and the list is still on
                    # screen, so the row is kept without its details and no back is pressed.
                    tapped = bool(enrich_on_the_fly and element) and tap_element_human(
                        self.device, element, logger=self.logger)
                    if enrich_on_the_fly and element and not tapped:
                        self.logger.warning(f"⚠️ @{username} not tapped (bounds unusable or tap failed): kept without profile details")
                    if tapped:
                        try:
                            time.sleep(1.5)

                            # Everything done WHILE ON the profile — identical whether we got here
                            # by tapping a row or by navigating to a username (see _scrape_usernames).
                            filter_reason = self._capture_profile_on_screen(
                                username=username,
                                profile_data=profile_data,
                                profile_preexisted=_profile_preexisted,
                                deep_qualify=deep_qualify,
                                deep_qualify_max_following=deep_qualify_max_following,
                            )
                            if filter_reason:
                                self.logger.info(f"⏭️  @{username} — skipped ({filter_reason})")
                                IPCEmitter.emit_profile_skipped(username, filter_reason)
                                self._back_to_list(strategy)
                                # The rows were read before the visit: the list may have moved
                                # since, so read it again rather than tap the next stale row.
                                break

                            self._back_to_list(strategy)

                        except Exception as e:
                            self.logger.warning(f"Failed to enrich @{username}: {e}")
                            # Try to go back anyway
                            try:
                                self.device.press("back")
                                time.sleep(0.5)
                            except Exception as back_error:
                                self.logger.warning(f"Going back to the list after @{username} failed too: {back_error}")
                    
                    scraped.append(profile_data)
                    self.scraped_profiles.append(profile_data)
                    profile_id = self._save_profile_immediately(profile_data, source_post_url=source_post_url)

                    # Signal Agent panel that this profile has been saved (completes the visit card)
                    _pic_b64 = profile_data.pop('profile_pic_base64', None)
                    if avatars is not None and not self._profile_has_picture(username):
                        _pic_b64 = avatars.picture_of(follower)
                    IPCEmitter.emit_profile_captured(username, profile_data, profile_pic_base64=_pic_b64)

                    # AI qualification (if enabled and profile was enriched with bio data)
                    if enrich_on_the_fly and profile_id and getattr(self, '_ai_service', None) and not profile_data.get('is_private', False):
                        self._qualify_profile_ai(profile_data, profile_id)

                    new_count += 1
                    
                    # Update progress with current count
                    progress.update(
                        task, 
                        advance=1,
                        description=f"[cyan]{action_desc} {source_type.lower()} ({len(scraped):,}/{progress_total:,})..."
                    )
                    
                    if len(scraped) >= max_count:
                        break
                    
                    # When enriching on-the-fly, navigating away and back makes
                    # all remaining elements in `visible` stale (their cached bounds
                    # now point to the wrong UI nodes after the followers list reloads).
                    # Break so the outer while loop re-fetches fresh elements.
                    if enrich_on_the_fly:
                        break
                
                # Check if there are still unprocessed profiles in the current visible set.
                # In enrich_on_the_fly mode we process one profile per outer loop iteration
                # (break after each to avoid stale element refs). We must NOT scroll until
                # every currently visible profile has been processed.
                has_unprocessed_visible = any(
                    f.get('username') and f.get('username') not in seen_usernames
                    for f in visible
                )
                
                if new_visible_count == 0:
                    # Check if there's a "See more" / "Load more" button before giving up
                    if strategy.check_load_more():
                        self.logger.info("✅ Clicked 'See more' - waiting for new profiles to load")
                        time.sleep(2.0)
                        continue  # Re-process without counting as a failed scroll

                    self.logger.debug("No new user on this screen")
                    
                    # Check suggestions only after collecting enough profiles
                    if strategy.enable_suggestions_check and len(scraped) >= min_profiles_before_suggestions_check:
                        if strategy.is_in_suggestions():
                            suggestions_check_count += 1
                            if suggestions_check_count >= 2:
                                self.logger.info("📋 Reached suggestions section - stopping")
                                break
                        else:
                            suggestions_check_count = 0
                    
                    # Get current visible usernames before scroll
                    current_usernames = set(f.get('username') for f in visible if f.get('username'))

                    # Scroll to find more
                    strategy.scroll_down()
                    scrolls_made += 1
                    reading_follows_scroll = True
                    
                    # Wait for content to actually change (not just a fixed delay)
                    max_wait_attempts = 5
                    for wait_attempt in range(max_wait_attempts):
                        time.sleep(1.0)  # Wait 1s between checks
                        new_visible = strategy.get_visible()
                        new_usernames = set(f.get('username') for f in new_visible if f.get('username'))
                        
                        # Check if we have new usernames (content loaded)
                        if new_usernames != current_usernames and len(new_usernames - seen_usernames) > 0:
                            self.logger.debug(f"✅ New content loaded after {wait_attempt + 1}s")
                            break
                        
                        if wait_attempt == max_wait_attempts - 1:
                            self.logger.debug(f"⏳ Content unchanged after {max_wait_attempts}s")
                    
                    # Check for "And X others"indicator (limited list end)
                    if strategy.is_end_reached():
                        self.logger.info("📋 Reached 'And X others' - end of accessible profiles")
                        break
                    
                    # Check for suggestions section
                    if strategy.enable_suggestions_check and strategy.is_suggestions_visible():
                        self.logger.info("📋 Reached suggestions section - end of real profiles")
                        break
                else:
                    # Only scrollwhen all currently visible profiles have been processed.
                    # In enrich_on_the_fly mode we break after each profile and re-fetch,
                    # so visible may still contain unprocessed profiles — don't scroll yet.
                    if not has_unprocessed_visible:
                        # Scroll down to reveal more profiles
                        strategy.scroll_down()
                        scrolls_made += 1
                        reading_follows_scroll = True
                        
                        # Wait for Instagram to finish loading (detect spinner)
                        max_loading_wait = 10  # Max 10 seconds waiting for loading
                        for _ in range(max_loading_wait):
                            time.sleep(1.0)
                            if not strategy.is_loading():
                                self.logger.debug("✅ Loading complete, continuing...")
                                break
                        else:
                            self.logger.debug("⏳ Loading timeout, continuing anyway...")
        
        if reactions is not None:
            reactions.close()

        # Log final count vs expected
        if total_available and len(scraped) < total_available:
            self.logger.info(f"📊 Scraped {len(scraped)}/{total_available} ({len(scraped)*100//total_available}%) - some may be hidden/private")
        
        return scraped

    def _qualify_profile_ai(self, profile: dict, profile_id: int) -> None:
        """Classify profile using AI (vision model if screenshot available, text-based otherwise)."""
        import time as _time, json as _json, os as _os

        username = profile.get('username', '')
        screenshot_path = profile.get('_screenshot_path')

        if profile.get('is_private', False):
            self.logger.debug(f"⏭ @{username}: private account — skipping AI classification")
            return

        # ── Vision-based classification (screenshot captured on profile page) ──────
        if screenshot_path and _os.path.exists(screenshot_path):
            result = {'success': False}
            try:
                result = self._ai_service.classify_profile_niche(
                    username=username,
                    screenshot_path=screenshot_path,
                    profile_context=profile,
                    response_language=self.config.get('response_language', 'en'),
                )
            except Exception as e:
                self.logger.warning(f"Vision classification failed for @{username}: {e}")
                if self._ipc:
                    self._ipc.ai_error(str(e), username)
            finally:
                try:
                    _os.remove(screenshot_path)
                except Exception as e:
                    self.logger.warning(f"The AI screenshot of @{username} was not deleted ({screenshot_path}): {e}")

            if result.get('success'):
                c = result.get('classification', {})
                niche = c.get('niche', '')
                niche_category = c.get('niche_category', 'other')
                summary = c.get('summary', '')
                analysis = f"[{niche_category}] {niche}" + (f" · {summary}" if summary else "")
                self.logger.info(f"🤖 @{username}: {analysis}")
                # No score in scraping mode — store niche classification in ai_analysis
                self._update_scraped_profile_ai(profile_id, None, True, analysis)
                # Save cities extracted from bio
                cities_raw = c.get('cities', [])
                if isinstance(cities_raw, str):
                    cities_raw = [cities_raw] if cities_raw.strip() else []
                cities = [s.strip() for s in cities_raw if s.strip()]
                if cities:
                    city_str = ', '.join(cities)
                    try:
                        self._local_db().update_profile_city(profile_id, city_str)
                        self.logger.info(f"📍 @{username}: cities={city_str}")
                    except Exception as e:
                        self.logger.debug(f"Could not save cities for @{username}: {e}")
            return

        # ── Text-based fallback (no screenshot available) ────────────────────────
        qualification_prompt = self.config.get('ai_qualification_prompt', '')
        if not qualification_prompt:
            return

        if self._ipc:
            self._ipc.ai_profile_analyzing(
                username,
                prompt=f"Qualifying @{username} for niche",
                model=getattr(self._ai_service, 'model_analysis', None),
            )

        system_prompt = (
            "You are an Instagram profile qualification assistant.\n"
            "Score this profile from 0 to 10 based on how well it matches the criteria.\n"
            'Reply ONLY with valid JSON: {"score": 7, "qualified": true, "reason": "brief reason"}\n'
            "A profile is qualified if score >= 6."
        )
        user_prompt = (
            f"Qualification criteria:\n{qualification_prompt}\n\n"
            f"Profile:\n"
            f"- Username: @{username}\n"
            f"- Full name: {profile.get('full_name', '')}\n"
            f"- Bio: {profile.get('biography', 'N/A')}\n"
            f"- Category: {profile.get('business_category', 'N/A')}\n"
            f"- Followers: {profile.get('followers_count', 0)}\n"
            f"- Following: {profile.get('following_count', 0)}\n"
            f"- Posts: {profile.get('posts_count', 0)}\n"
            f"- Business account: {profile.get('is_business', False)}\n"
            f"- Verified: {profile.get('is_verified', False)}\n"
            f"- Account based in: {profile.get('account_based_in', 'N/A')}"
        )

        t0 = _time.time()
        result = self._ai_service.text_completion(system_prompt, user_prompt, temperature=0.2,
                                                  max_tokens=150, label=f'qualify_profile @{username}',
                                                  kind=AI_SPEND_PROFILE)
        duration_ms = int((_time.time() - t0) * 1000)

        if not result.get('success'):
            if self._ipc:
                self._ipc.ai_error(result.get('error', 'Qualification failed'), username)
            return

        try:
            text = result['text'].strip()
            if '```' in text:
                text = text.split('```')[1]
                if text.startswith('json'):
                    text = text[4:]
            data = _json.loads(text.strip())
        except Exception as e:
            self.logger.warning(f"AI qualification JSON parse error for @{username}: {e}")
            if self._ipc:
                self._ipc.ai_error(f"Parse error: {e}", username)
            return

        score = int(data.get('score', 0))
        qualified = bool(data.get('qualified', score >= 6))
        reason = data.get('reason', '')

        result_text = f"Score {score}/10 — {'✅ Qualified' if qualified else '❌ Not qualified'}"
        if reason:
            result_text += f" · {reason}"

        if self._ipc:
            self._ipc.ai_profile_analyzed(
                username=username,
                result=result_text,
                duration_ms=duration_ms,
                model=result.get('model'),
                provider='openrouter',
                cost_usd=result.get('cost_usd'),
                classification={'score': score, 'qualified': qualified, 'reason': reason},
            )

        self.logger.info(f"🤖 AI @{username}: {result_text}")
        self._update_scraped_profile_ai(profile_id, score, qualified, reason)

    def _announce_post_url(self, post_url: str, hashtag: str) -> None:
        """Tell the Agent panel which hashtag post is open."""
        if self._ipc:
            self._ipc.send("post_url_found", url=post_url, hashtag=hashtag)

    def _scrape_hashtag(self) -> Dict[str, Any]:
        """Scrape profiles from one or more hashtags."""
        # Support both hashtags list (new) and single hashtag (backward compat)
        hashtags = self.config.get('hashtags', [])
        if not hashtags:
            single = self.config.get('hashtag', '')
            if single:
                hashtags = [single]
        if not hashtags:
            return {"success": False, "error": "No hashtag provided"}

        scrape_likers = self.config.get('scrape_likers', True)
        scrape_commenters = self.config.get('scrape_commenters', False)
        max_profiles = self.config.get('max_profiles', 200)
        max_posts = self.config.get('max_posts', 50)

        total_scraped = 0
        posts_checked_total = 0
        # La surface d'un hashtag est sa GRILLE de resultats. L'ouvrir est ce qui separe « ce
        # hashtag n'avait rien » de « on n'y est jamais arrive » -- voir `outcome`.
        sources_reached = 0
        sources_failed = 0

        for hashtag in hashtags:
            if not self._should_continue():
                break
            if total_scraped >= max_profiles:
                break

            console.print(f"\n[cyan]📍 Navigating to #{hashtag}...[/cyan]")

            # Navigate to hashtag
            if not self.nav_actions.navigate_to_hashtag(hashtag):
                self.logger.error(f"Failed to navigate to #{hashtag}")
                sources_failed += 1
                continue

            sources_reached += 1
            time.sleep(2)

            posts_checked = 0
            remaining = max_profiles - total_scraped
            console.print(f"[cyan]🔍 Scraping #{hashtag} ({post_session_type(self.config)}, max {remaining} profiles)...[/cyan]")

            # Track which post grid positions have already been clicked this hashtag
            # so we never re-open the same thumbnail after pressing back.
            seen_post_positions: set = set()
            no_new_posts_scrolls = 0  # consecutive scrolls that produced no new post to click
            max_no_new_posts_scrolls = 3

            while total_scraped < max_profiles and posts_checked < max_posts and self._should_continue():
                # Click the next unseen post thumbnail
                clicked = self._click_next_post(seen_post_positions)
                if not clicked:
                    # All currently visible posts have been processed — scroll the
                    # hashtag grid to load the next batch of thumbnails.
                    no_new_posts_scrolls += 1
                    if no_new_posts_scrolls >= max_no_new_posts_scrolls:
                        self.logger.info("No more new posts in hashtag grid after scrolling")
                        break
                    self.logger.debug(f"All visible posts processed, scrolling hashtag grid ({no_new_posts_scrolls}/{max_no_new_posts_scrolls})...")
                    self.scroll_actions.scroll_down()
                    time.sleep(1.5)
                    continue  # retry without incrementing posts_checked

                no_new_posts_scrolls = 0
                posts_checked += 1
                time.sleep(1.5)

                # Get post URL first for dedup and tracking (needed by both likers and commenters)
                post_url = self._get_post_url()
                if post_url:
                    self.logger.info(f"🔗 URL du post récupérée : {post_url}")
                    self._announce_post_url(post_url, hashtag)
                    try:
                        _db = self._local_db()
                        if _db.is_post_url_already_scraped(post_url):
                            self.logger.info(f"⏭️  Post already scraped: {post_url} — skipping")
                            self.device.press("back")
                            time.sleep(1)
                            continue
                    except Exception as _e:
                        self.logger.debug(f"Post URL dedup check failed: {_e}")
                else:
                    self.logger.debug("Could not retrieve post URL (share button unavailable)")

                enrich_profiles = self.config.get('enrich_profiles', False)
                post_author = self._read_open_post_author()

                if scrape_likers:
                    likers = self._scrape_likers_of_open_post(
                        max_count=min(20, max_profiles - total_scraped),
                        source_type='HASHTAG_LIKER',
                        source_name=hashtag,
                        source_post_url=post_url,
                        post_author=post_author,
                    )
                    total_scraped += len(likers)

                if scrape_commenters and total_scraped < max_profiles:
                    # Open comments and scrape commenters
                    commenters = self._scrape_post_commenters(
                        max_count=min(20, max_profiles - total_scraped),
                        source_name=hashtag,
                        enrich_on_the_fly=enrich_profiles,
                        source_post_url=post_url,
                        post_author=post_author,
                    )
                    total_scraped += len(commenters)

                # Go back to hashtag grid
                self.device.press("back")
                time.sleep(1)

            console.print(f"[green]✅ #{hashtag}: {total_scraped} profiles scraped ({posts_checked} posts checked)[/green]")

        return {
            **scraping_outcome(
                sources_reached=sources_reached,
                sources_skipped=0,
                sources_failed=sources_failed,
                total_scraped=total_scraped,
            ),
            "total_scraped": total_scraped,
            "posts_checked": posts_checked_total,
            "hashtags_failed": sources_failed,
        }

    def _scrape_post_url(self) -> Dict[str, Any]:
        """Scrape likers and/or commenters from one or more post URLs."""
        # Support both post_urls list (new) and single post_url (backward compat)
        post_urls = self.config.get('post_urls', [])
        if not post_urls:
            single = self.config.get('post_url', '')
            if single:
                post_urls = [single]
        if not post_urls:
            return {"success": False, "error": "No post URL provided"}

        scrape_likers = self.config.get('scrape_likers', True)
        scrape_commenters = self.config.get('scrape_commenters', False)
        max_profiles = self.config.get('max_profiles', 200)
        enrich_profiles = self.config.get('enrich_profiles', False)
        total_scraped = 0
        # La surface d'un post est le post lui-meme : y arriver est la condition de tout le reste.
        sources_reached = 0
        sources_failed = 0

        for post_url in post_urls:
            if not self._should_continue():
                break
            if total_scraped >= max_profiles:
                break

            # Extract post ID from URL
            import re
            match = re.search(r'/p/([^/]+)/', post_url)
            post_id = match.group(1) if match else 'unknown'

            console.print(f"\n[cyan]📍 Navigating to post...[/cyan]")

            # Navigate to post via deep link
            if not self.nav_actions.navigate_to_post_url(post_url):
                self.logger.error(f"Failed to navigate to post: {post_url}")
                sources_failed += 1
                continue

            sources_reached += 1
            time.sleep(2)
            post_author = self._read_open_post_author()

            if scrape_likers:
                # Extract post metadata (likes count)
                console.print(f"[dim]📊 Getting post info...[/dim]")
                likes_count = self.ui_extractors.extract_likes_count_from_ui()

                remaining = max_profiles - total_scraped
                target_count = remaining
                if likes_count:
                    console.print(f"[green]✅ Post has {likes_count:,} likes[/green]")
                    if likes_count < remaining:
                        console.print(f"[dim]   Adjusting target: {likes_count:,} (instead of {remaining:,})[/dim]")
                        target_count = likes_count

                likers = self._scrape_likers_of_open_post(
                    max_count=target_count,
                    source_type='POST_LIKER',
                    source_name=post_id,
                    source_post_url=post_url,
                    post_author=post_author,
                )
                total_scraped += len(likers)
                if not likers:
                    self.logger.warning(f"No liker collected from post {post_id}")

            if scrape_commenters and total_scraped < max_profiles:
                console.print("[cyan]📍 Scraping commenters...[/cyan]")
                commenters = self._scrape_post_commenters(
                    max_count=max_profiles - total_scraped,
                    source_name=post_id,
                    enrich_on_the_fly=enrich_profiles,
                    source_post_url=post_url,
                    post_author=post_author,
                )
                total_scraped += len(commenters)

        return {
            **scraping_outcome(
                sources_reached=sources_reached,
                sources_skipped=0,
                sources_failed=sources_failed,
                total_scraped=total_scraped,
            ),
            "total_scraped": total_scraped,
            "posts_failed": sources_failed,
        }

    def _scrape_likers_of_open_post(self, max_count: int, source_type: str, source_name: str,
                                    source_post_url: Optional[str],
                                    post_author: Optional[str] = None) -> List[Dict[str, Any]]:
        """The likers of the post on screen, each one's profile opened when the run enriches; the
        likers sheet is closed behind. The one path of a hashtag's posts and of a post URL."""
        if not self._open_likers_list():
            return []
        time.sleep(1)
        likers = self._scrape_list(
            max_count=max_count,
            source_type=source_type,
            source_name=source_name,
            enrich_on_the_fly=self.config.get('enrich_profiles', False),
            source_post_url=source_post_url,
            strategy=make_likers_strategy(self),
            post_author=post_author,
        )
        self._close_likers_sheet()
        return likers

    def _open_likers_list(self) -> bool:
        """Open the likers list by clicking on like count (for hashtag scraping)."""
        return open_likers_list(self.device, self.ui_extractors, self.logger)
