"""Unified profile processing — extract, filter, interact, record.

Eliminates the duplicated "extract → check private → filter → interact → record"
pipeline found in 5+ workflow files.

Each workflow handles navigation TO/FROM the profile itself.
This mixin only handles what happens WHILE on the profile screen.
"""

import time
from typing import Optional, Dict, Any
from taktik.core.contract.shared import EXCLUDED_TERM
from taktik.core.social_media.instagram.actions.base.base_business.term_exclusion import profile_left_out_for_term
from taktik.core.database.instagram_workflow_state import InstagramWorkflowStateService
from taktik.core.shared.diagnostics import run_halt
from taktik.core.shared.telemetry.sink import emit_step
from taktik.core.social_media.instagram.actions.base.ipc import IPCEmitter
from taktik.core.shared.config import resolve_filter_criteria


#: The pipeline's source types whose profiles the app puts on a source, with the kind the contract
#: names it by (`instagram_profile_visit.source.kind`, the kinds of `source_progress`): the account
#: whose list is worked (followers or following), the hashtag, the post link. The other source types
#: (a Target Search selection, the suggestions, the notifications) have no source of their own.
_CONTACT_SOURCE_KINDS = {
    'FOLLOWER': 'target',
    'HASHTAG': 'hashtag',
    'POST_URL': 'post_url',
}


def contact_source(source_type: str, source_name: str) -> Optional[Dict[str, str]]:
    """The source a profile opened by this pipeline came from, as `instagram_profile_visit` carries it.

    Its value is the source as the run received it, the one `source_progress` names: the target's
    handle, the hashtag without the `#` its workflow puts in front (`#travel`), the post link.
    None when the source type has no source of its own, or the source no name.
    """
    kind = _CONTACT_SOURCE_KINDS.get(source_type)
    value = (source_name or '').strip()
    if kind == 'hashtag':
        value = value.removeprefix('#')
    if not kind or not value:
        return None
    return {'kind': kind, 'value': value}


class ProfileProcessingResult:
    """Standardized result from profile processing."""
    __slots__ = (
        'status', 'username', 'profile_data', 'interaction_result',
        'filter_reasons', 'error_message', 'navigation_failure'
    )
    
    # Status constants
    SUCCESS = 'interacted'
    SKIPPED_PROBABILITY = 'skipped_probability'
    FILTERED_PRIVATE = 'filtered_private'
    FILTERED_CRITERIA = 'filtered_criteria'
    # A RELATIONSHIP already existed. This status is distinct from a criteria
    # rejection: it is not a profile-criteria rejection, and confusing the two would
    # make the live panel and the session statistics unreadable.
    FILTERED_RELATIONSHIP = 'filtered_relationship'
    ERROR_NO_DATA = 'error_no_data'
    ERROR_INTERACTION = 'error_interaction'
    ERROR_EXCEPTION = 'error_exception'
    # The run was asked to stop (`run_halt`) while on this profile: not an error of the run, the
    # latch's motive says why. The caller makes no gesture after it and ends its loop.
    STOPPED = 'stopped'
    
    def __init__(self, status: str, username: str):
        self.status = status
        self.username = username
        self.profile_data = None
        self.interaction_result = None
        self.filter_reasons = []
        self.error_message = None
        #: Why the profile could not be opened (`ProfileNavigationFailure`), None otherwise.
        self.navigation_failure = None
    
    @property
    def actually_interacted(self) -> bool:
        return self.status == self.SUCCESS
    
    @property
    def was_filtered(self) -> bool:
        return self.status in (
            self.FILTERED_PRIVATE, self.FILTERED_CRITERIA, self.FILTERED_RELATIONSHIP
        )

    @property
    def was_relationship_skip(self) -> bool:
        return self.status == self.FILTERED_RELATIONSHIP
    
    @property
    def was_private(self) -> bool:
        return self.status == self.FILTERED_PRIVATE
    
    @property
    def was_error(self) -> bool:
        return self.status in (
            self.ERROR_NO_DATA, self.ERROR_INTERACTION, self.ERROR_EXCEPTION
        )

    @property
    def was_stopped(self) -> bool:
        return self.status == self.STOPPED
    
    @property
    def likes(self) -> int:
        return (self.interaction_result or {}).get('likes', 0)
    
    @property
    def follows(self) -> int:
        return (self.interaction_result or {}).get('follows', 0)
    
    @property
    def comments(self) -> int:
        return (self.interaction_result or {}).get('comments', 0)
    
    @property
    def stories(self) -> int:
        return (self.interaction_result or {}).get('stories', 0)
    
    @property
    def stories_liked(self) -> int:
        return (self.interaction_result or {}).get('stories_liked', 0)


class ProfileProcessingMixin:
    """Mixin: unified profile processing while on a profile screen.
    
    Handles: extract info → check private → apply filters → interact → record.
    Does NOT handle navigation to/from the profile — that's the caller's job.
    """

    # The navigation of the business action this mixin is part of, never set here.
    nav_actions: Any

    def _process_profile_on_screen(
        self,
        username: str,
        config: Dict[str, Any],
        source_type: str = 'UNKNOWN',
        source_name: str = '',
        account_id: int = None,
        session_id: int = None,
        navigate_if_needed: bool = False,
    ) -> ProfileProcessingResult:
        """
        Process a profile we are currently viewing (or can navigate to).
        
        This is the SINGLE implementation of the extract→filter→interact pipeline.
        
        Args:
            username: Target username
            config: Workflow config with filter_criteria, like_percentage, etc.
            source_type: 'HASHTAG', 'POST_URL', 'FOLLOWER', 'FEED', 'NOTIFICATIONS'
            source_name: e.g. '#travel', 'https://...', '@target_user', 'feed'
            account_id: For DB recording
            session_id: For DB recording
            navigate_if_needed: If True, navigate to profile first
            
        Returns:
            ProfileProcessingResult with status, profile_data, interaction_result
        """
        result = ProfileProcessingResult('pending', username)
        # Cadence heartbeat: a profile's extract->filter->(AI)->interact phase is the
        # main source of long silent gaps (tens of seconds with no tap/scroll). We
        # stamp a start/done step_metric around it so the run log + cadence can
        # attribute that time (and its outcome) instead of showing a mystery gap.
        analysis_t0 = 0.0
        analysis_started = False

        try:
            # === 1. Navigate if needed ===
            if navigate_if_needed:
                if not self.nav_actions.navigate_to_profile(username):
                    result.status = ProfileProcessingResult.ERROR_NO_DATA
                    result.error_message = 'Navigation failed'
                    result.navigation_failure = getattr(self.nav_actions, "last_profile_navigation_failure", None)
                    self.logger.warning(f"Cannot navigate to @{username}")
                    return result

            # We are on the profile now — open/refresh its live card in the Taktik
            # Agent copilot. Centralized here (the single extract->filter->interact
            # pipeline) so EVERY profile workflow opens a card — Target, Hashtag,
            # Post Likers, post_url — not only Target. The Target-specific callers
            # used to emit this themselves; those duplicates have been removed. The line says which
            # source the profile came from: the app keeps one contact per source from it.
            IPCEmitter.emit_profile_visit(username, source=contact_source(source_type, source_name))

            analysis_t0 = time.time()
            analysis_started = True
            emit_step("analysis", action="start", target=username, source_type=source_type)

            # === 2. Extract profile info ===
            # The FULL bio (auto-expanded if truncated) + website + business category now come
            # from the STANDARD extraction (enrich gates only the heavier About-account
            # navigation, which this path does not need). They feed bio keyword filtering and
            # AI qualification — a truncated bio would silently degrade both.
            profile_data = self.profile_business.get_complete_profile_info(
                username=username, navigate_if_needed=False
            )
            
            if not profile_data:
                result.status = ProfileProcessingResult.ERROR_NO_DATA
                result.error_message = 'Profile data extraction failed'
                self.logger.warning(f"Could not get profile data for @{username}")
                return result
            
            result.profile_data = profile_data

            # === The account's excluded terms ===
            # First of the checks, before any AI call or gesture: a profile term in the handle, the
            # name or the bio leaves the profile out, filtered like a criterion (counted, recorded).
            if profile_left_out_for_term(self, username, profile_data):
                self._leave_filtered(
                    result, ProfileProcessingResult.FILTERED_CRITERIA, [EXCLUDED_TERM], 'profiles_filtered',
                    profile_data, source_type, source_name, account_id, session_id,
                )
                return result

            # === 3. Check private ===
            if profile_data.get('is_private', False):
                result.status = ProfileProcessingResult.FILTERED_PRIVATE
                result.filter_reasons = ['Private profile']
                self.logger.info(f"🔒 Private profile @{username} - skipped")
                self.stats_manager.increment('private_profiles')
                self._record_filtered_in_db(
                    username, 'Private profile', source_type, source_name,
                    account_id, session_id
                )
                IPCEmitter.emit_action('private', username, {
                    'followers_count': profile_data.get('followers_count', 0),
                })
                return result
            
            # === Existing relationship ===
            # Placed AFTER the extraction, since the header button is already read, and BEFORE
            # the filters and the qualification: a profile skipped here costs neither action
            # budget nor a qualification call. Without this guard, an existing follower was
            # re-targeted as a fresh one, the follow-back button coming back as followable.
            filter_criteria = resolve_filter_criteria(config)
            relationship_reason = self._relationship_skip_reason(username, profile_data, filter_criteria)
            if relationship_reason:
                self.logger.info(f"🤝 @{username} ignore — {relationship_reason}")
                # The record is MANDATORY: without it the already-handled check would never see
                # this profile and the bot would come back to it on every pass, indefinitely.
                self._leave_filtered(
                    result, ProfileProcessingResult.FILTERED_RELATIONSHIP, [relationship_reason],
                    'relationship_skipped', profile_data, source_type, source_name, account_id, session_id,
                )
                return result

            # === 4. Apply filters ===
            filter_result = self.filtering_business.apply_comprehensive_filter(
                profile_data, filter_criteria
            )
            
            if not filter_result.get('suitable', False):
                reasons = filter_result.get('reasons', [])
                self.logger.info(f"🚫 @{username} filtered: {', '.join(reasons)}")
                self._leave_filtered(
                    result, ProfileProcessingResult.FILTERED_CRITERIA, reasons, 'profiles_filtered',
                    profile_data, source_type, source_name, account_id, session_id,
                )
                return result
            
            # === 5. Perform interactions ===
            # The run's lock BEFORE the engine: the AI hooks wrapped around it pay for a capture
            # and a classification first. A blocked run neither pays nor loses the profile,
            # which is not marked processed and stays for a later run (STOPPED, set below).
            if run_halt.arret_demande():
                return result
            interaction = self._perform_interactions_on_profile(
                username, config, profile_data=profile_data
            )
            result.interaction_result = interaction
            acted = bool(interaction and interaction.get('actually_interacted', False))

            # Left for a post of sexual content: filtered like a criterion, so the next pass says the
            # profile is already filtered, and why, rather than coming back to it once it may be revisited.
            # Nothing done on it, it is a filtered profile; what the start phase did stays done and counted.
            left_profile = interaction.get('left_profile') if interaction else None
            if left_profile and not acted:
                self._leave_filtered(
                    result, ProfileProcessingResult.FILTERED_CRITERIA, [left_profile], 'profiles_filtered',
                    profile_data, source_type, source_name, account_id, session_id,
                )
                return result
            if left_profile:
                self._record_filtered_in_db(username, left_profile, source_type, source_name, account_id, session_id)

            # The engine leaves on the lock too: with nothing done, the profile is not lost either.
            if not acted and run_halt.arret_demande():
                return result

            if acted:
                result.status = ProfileProcessingResult.SUCCESS
                self.logger.success(f"✅ Successful interaction with @{username}")
            elif interaction and interaction.get('technical_failure'):
                result.status = ProfileProcessingResult.ERROR_INTERACTION
                result.error_message = (
                    f"Interaction failed at {interaction.get('failure_stage') or 'unknown stage'}"
                )
                self.logger.warning(
                    f"@{username} not marked processed: {result.error_message}"
                )
                return result
            else:
                result.status = ProfileProcessingResult.SKIPPED_PROBABILITY
                self.logger.debug(f"@{username} visited but no interaction (probability)")

            # Mark as processed in DB on EVERY successful visit — interacted OR
            # skipped-by-probability. A visited-but-not-interacted profile used to
            # leave no `interactions` row, so the `already_processed` check missed it
            # and a later pass / followers-list re-scroll re-visited and re-qualified
            # the same profile (confirmed on the live DB: @sample_profile was
            # visited once with no row, then fully re-processed ~5 min later).
            InstagramWorkflowStateService.mark_profile_as_processed(
                username, source_name, account_id, session_id
            )

            return result
            
        except Exception as e:
            result.status = ProfileProcessingResult.ERROR_EXCEPTION
            result.error_message = str(e)
            self.logger.error(f"Error processing @{username}: {e}")
            return result
        finally:
            # A run asked to stop ends its profile STOPPED, whatever the profile came to (what was
            # done on it is recorded already): no error of the run, and the caller leaves the
            # screen as it is. Settled here, on every way out, before the heartbeat says it.
            if run_halt.arret_demande():
                result.status = ProfileProcessingResult.STOPPED
                result.error_message = None
            # One done-heartbeat per profile, carrying the elapsed time + the outcome
            # (interacted / filtered_private / filtered_criteria / skipped / error / stopped), so
            # the silent per-profile time is attributed in the cadence and run log.
            if analysis_started:
                emit_step(
                    "analysis", action="done", target=username,
                    duration_ms=int((time.time() - analysis_t0) * 1000),
                    outcome=result.status,
                )

    def _relationship_skip_reason(
        self, username: str, profile_data: Dict[str, Any], filter_criteria: Dict[str, Any]
    ) -> Optional[str]:
        """Should this profile be skipped because a relationship already exists?

        Two INDEPENDENT axes, both off by default, so the behaviour is unchanged without
        any setting:
          - skip_follows_us:        the button offers to follow back, so THEY follow us.
          - skip_already_following: the button says following, so WE follow them.

        An unreadable state is RE-READ once, since the header may not be populated yet, and
        then let through when it stays unreadable. The guard is a targeting optimisation and
        must never lose valid targets on an unstable read. The case is logged, so its real
        frequency can be measured.
        """
        skip_follows_us = bool(filter_criteria.get('skip_follows_us', False))
        skip_already_following = bool(filter_criteria.get('skip_already_following', False))
        if not skip_follows_us and not skip_already_following:
            return None

        state = (profile_data or {}).get('follow_button_state', 'unknown')
        if state == 'unknown':
            try:
                state = self.click_actions.get_follow_button_state()
                # Re-reading it is pointless unless it is remembered for the rest of the handling.
                if isinstance(profile_data, dict):
                    profile_data['follow_button_state'] = state
            except Exception as exc:  # noqa: BLE001 — never fatal
                self.logger.debug(f"Relation @{username} : relecture impossible ({exc})")
                state = 'unknown'
            if state == 'unknown':
                self.logger.debug(f"Relation @{username} : etat illisible -> on interagit")
                return None

        if skip_follows_us and state == 'follow_back':
            return 'Already follows us'
        if skip_already_following and state in ('following', 'requested'):
            return 'Already followed by us'
        return None

    def _leave_filtered(
        self, result: ProfileProcessingResult, status: str, reasons: list, stat: str,
        profile_data: Dict[str, Any], source_type: str, source_name: str,
        account_id: int, session_id: int,
    ) -> None:
        """A profile left out by a filter, said the one way: its status and reasons, the counter `stat`,
        the filtered row (the already-handled check reads it: without it the profile would be met
        again on every pass) and the `filter` action of the live panel."""
        username = result.username
        result.status = status
        result.filter_reasons = list(reasons)
        self.stats_manager.increment(stat)
        self._record_filtered_in_db(
            username, ', '.join(reasons), source_type, source_name, account_id, session_id
        )
        IPCEmitter.emit_action('filter', username, {
            'reasons': list(reasons),
            'followers_count': profile_data.get('followers_count', 0),
        })

    def _record_filtered_in_db(
        self, username: str, reason: str, source_type: str,
        source_name: str, account_id: int, session_id: int
    ) -> None:
        """Record a filtered profile in the database. Silent on failure."""
        try:
            InstagramWorkflowStateService.record_filtered_profile(
                username=username,
                reason=reason,
                source_type=source_type,
                source_name=source_name,
                account_id=account_id,
                session_id=session_id
            )
        except Exception as e:
            self.logger.debug(f"Error recording filtered profile @{username}: {e}")
