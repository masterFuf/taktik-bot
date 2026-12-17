"""Unified interaction engine — perform interactions on profile, view stories, IPC events."""

import time
import random
from typing import Optional, Dict, Any, List

from taktik.core.social_media.instagram.actions.base.ipc import IPCEmitter
from taktik.core.social_media.instagram.actions.base.base_business.term_exclusion import profile_left_out_for_term
from taktik.core.database.instagram_workflow_state import InstagramWorkflowStateService
from taktik.core.shared.behavior.interaction_plan import (
    allows_follow_alone,
    apply_relevance_gating,
    build_interaction_plan,
    empty_interaction_plan,
    interaction_plan_from_payload,
    mask_exhausted_intents,
    resolve_against_availability,
    sample_story_like_count,
    sample_story_like_slots,
)
from taktik.core.shared.config.filters import resolve_filter_criteria
from taktik.core.shared.filtering.profile_filters import deserves_a_follow
from taktik.core.shared.diagnostics import run_halt
from taktik.core.shared.telemetry import emit_step
from taktik.core.shared.diagnostics.action_block import look_for_action_block
from taktik.core.social_media.instagram.ui.detectors.action_block import detector_of
from taktik.core.shared.behavior.dwell import story_dwell
from taktik.core.social_media.instagram.actions.atomic.story_state import compare_slides, observe_slide


def why_like_fell_short(
    *,
    technical_failure: bool,
    failure_stage: Optional[str],
    posts_count: Optional[int],
    min_likes: int,
    likes_refused: int = 0,
    already_liked: int = 0,
    passed_by_draw: int = 0,
    posts_seen: Optional[int] = None,
    posts_excluded: int = 0,
) -> str:
    """Dire POURQUOI le like n'a pas atteint son seuil, au lieu de deviner.

    Le message affichait « (not enough posts) » quelle que soit la cause -- et la plus frequente
    est l'inverse de ce qu'il affirmait : la grille n'a pas pu s'ouvrir, sur des profils qui en
    ont des centaines (@demo_gi_sen, 1004 publications, 06/09). L'etape d'echec remonte deja
    jusqu'ici (`failure_stage`), elle n'etait simplement pas lue.

    Ordre volontaire : un echec technique explique tout le reste, y compris un compte de
    publications qui paraitrait faible. Et `posts_count` a `None` veut dire « inconnu », jamais
    « zero » -- on ne l'accuse pas d'une ignorance.

    Puis ce que la marche dans les publications a compte (`like_posts_with_sequential_scroll`) :
    des likes que l'ecran n'a pas pris, des publications deja aimees, des publications que le tirage
    a passees avant que la marche s'arrete. « the likes did not land » ne reste que quand aucun de
    ces comptes n'explique l'ecart.
    """
    if technical_failure:
        return f"the post grid could not be opened ({failure_stage or 'unknown stage'})"
    if posts_count is not None:
        try:
            total = int(posts_count)
        except (TypeError, ValueError):
            total = None
        if total is not None and total < min_likes:
            return f"the profile only has {total} post(s)"
    if posts_excluded:
        return f"{posts_excluded} post(s) were left out for the account's excluded terms"
    if likes_refused:
        return f"the screen did not take {likes_refused} like(s)"
    if already_liked:
        return f"{already_liked} post(s) were liked already"
    if passed_by_draw:
        seen = f" after {posts_seen} post(s)" if posts_seen else ""
        return f"the draw passed {passed_by_draw} post(s) and the posts ran out{seen}"
    return "the likes did not land"


class InteractionEngineMixin:
    """Mixin: moteur d'interaction unifié (perform_interactions, stories, IPC events)."""

    _VISIBLE_PROFILE_RELATION_STATES = {
        'follow', 'follow_back', 'following', 'requested', 'message',
    }

    def _count_live(self, stat_name: str, value: int = 1) -> None:
        """Move a live counter THE INSTANT the gesture lands.

        `BaseStatsManager.increment` publishes a stats snapshot on every call, so counting
        here — inside the engine, right after the tap — is what makes the desktop live panel
        tick action by action. The callers used to add the profile's totals afterwards
        (`increment('likes', 3)`), which meant the panel sat still for the whole profile and
        then jumped by 3; that aggregation has been removed from them, so counting here is
        the single source and cannot double-count.
        """
        manager = getattr(self, 'stats_manager', None)
        if manager is None:
            return
        try:
            manager.increment(stat_name, value)
        except Exception as e:
            self.logger.debug(f"Live counter {stat_name} failed: {e}")

    def _perform_interactions_on_profile(
        self,
        username: str,
        config: Dict[str, Any],
        profile_data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Perform interactions (like, follow, comment, story) on a profile
        we are ALREADY viewing. Does NOT navigate or filter.
        
        All workflows delegate here so interaction logic is in one place.
        
        Args:
            username: Target username
            config: Workflow config (supports both percentage and probability keys)
            profile_data: Already-extracted profile data (for follow_button_state check, IPC events)
            
        Returns:
            Dict with keys: likes, follows, comments, stories, stories_liked, actually_interacted;
            and left_profile, the filter reason of a profile the walk of its posts left before any
            gesture on a post (`PROFILE_LEFT_ADULT_CONTENT`), when it did.
        """
        result = {
            'likes': 0, 'follows': 0, 'comments': 0,
            'stories': 0, 'stories_liked': 0,
            'actually_interacted': False
        }

        # The run's lock (a block seen on the previous profile, during the navigation to this
        # one, a lost phone): not one write here. Target, hashtag, post_url, likers and the feed
        # author visits go through this door (the autopilot and the notifications do not).
        halt = run_halt.arret_demande()
        if halt:
            self.logger.warning(f"⛔ Run stop requested ({halt.get('code')}) — no interaction on @{username}")
            return result

        # The account's excluded terms, for a caller that acts on a profile without the profile
        # pipeline (the Feed's visit of a post author): no gesture on a profile left out.
        if profile_left_out_for_term(self, username, profile_data):
            return result

        try:
            injected_decision = (profile_data or {}).get('ai_agent_decision')
            configured_decision_mode = config.get('ai_decision_mode') == 'decide'
            uses_injected_decision = configured_decision_mode or (
                isinstance(injected_decision, dict)
                and injected_decision.get('mode') == 'decide'
            )
            if uses_injected_decision and not isinstance(injected_decision, dict):
                injected_decision = {
                    'mode': 'decide',
                    'ok': False,
                    'error': 'No profile decision was provided',
                    'decision': {
                        'dryRun': bool(config.get('ai_decision_dry_run', True)),
                        'score': None,
                        'reason': 'Aucune décision reçue : aucune action exécutée.',
                        'notes': [],
                    },
                }
            decision_details = (
                injected_decision.get('decision')
                if uses_injected_decision and isinstance(injected_decision.get('decision'), dict)
                else {}
            )
            decision_dry_run = (
                bool(decision_details.get(
                    'dryRun', config.get('ai_decision_dry_run', True)
                )) if uses_injected_decision else False
            )
            interactions_to_do = (
                [] if uses_injected_decision else self._determine_interactions_from_config(config)
            )
            # Resolve the per-profile plan: turns the rolled intents into concrete
            # quantities — a likes target sampled PROPORTIONALLY to the profile's post count
            # (a 10-post account gets few likes, a 500-post one can take more) and the single
            # story slide to like (a human likes one slide, not all).
            posts_count = (profile_data or {}).get('posts_count')
            if uses_injected_decision:
                # Electron already selected actions and quantities. The public Bot validates hard
                # execution bounds only; a failed/missing response becomes an empty plan.
                decision_payload = injected_decision if isinstance(injected_decision, dict) else {}
                plan = interaction_plan_from_payload(
                    decision_payload.get('plan') if decision_payload.get('ok') else None,
                    config,
                )
            else:
                # Strictly compatible off/enrich path: probabilities still own selection. The
                # session's like appetite makes runs differ without moving the long-run average.
                appetite = getattr(getattr(self, 'behavior_state', None), 'like_appetite', 0.0)
                plan = build_interaction_plan(
                    config, interactions_to_do, posts_count=posts_count, appetite=appetite,
                )
            # === FOLLOWS KEPT FOR THE PROFILES LIKELY TO FOLLOW BACK (opt-in) ===
            # The follow only: the likes and the stories of the plan stay.
            if plan.do_follow and not deserves_a_follow(profile_data or {}, resolve_filter_criteria(config)):
                plan, _ = mask_exhausted_intents(plan, {'follow'})
                self.logger.info(f"📵 @{username}: follow retiré — trop peu d'abonnements pour ses abonnés")
                emit_step("follow_kept", action="mask", target=username, masked=['follow'])

            # === SPENT BUDGETS ===
            # A spent budget removes ITS OWN intent instead of ending the session: the run keeps
            # liking and watching stories on what it still has. Covers both the per-session
            # ceilings (follows, likes) and the daily sub-quotas -- one rule, one place.
            # No-op in standalone (no caps injected).
            session = getattr(self, 'session_manager', None)
            if session is not None and hasattr(session, 'exhausted_intents'):
                try:
                    spent = session.exhausted_intents()
                except Exception as e:
                    self.logger.debug(f"Daily quota read failed (no masking): {e}")
                    spent = None
                plan, quota_masked = mask_exhausted_intents(plan, spent)
                if quota_masked:
                    self.logger.info(
                        f"📵 @{username}: {', '.join(quota_masked)} désactivé(s) — budget atteint"
                    )
                    emit_step("daily_quota", action="mask", target=username, masked=quota_masked)

            # === RELEVANCE GATING (opt-in) ===
            # The AI engagement verdict + gating settings ride on profile_data (set by the
            # profile-analysis hook). apply_relevance_gating decides whether to skip this
            # profile entirely and/or mask planned intents the verdict advises against.
            # Fail-open: no verdict/disabled → passthrough (today's behaviour). In dry-run it
            # only REPORTS what it would do, so the operator can vet verdict quality first.
            gate = None if uses_injected_decision else apply_relevance_gating(
                plan,
                (profile_data or {}).get('ai_engagement'),
                (profile_data or {}).get('ai_relevance_gating'),
            )
            if gate is not None and gate.active:
                score_str = f"{gate.score:.2f}" if isinstance(gate.score, (int, float)) else "?"
                if gate.would_skip:
                    prefix = "[dry-run] " if gate.dry_run else ""
                    self.logger.info(
                        f"🛑 {prefix}Relevance gate @{username}: not worth engaging "
                        f"(score {score_str}){' · ' + gate.reason if gate.reason else ''}"
                    )
                    emit_step("relevance_gate", action="skip", target=username,
                              score=gate.score, dry_run=gate.dry_run, reason=gate.reason)
                    IPCEmitter.emit_action('relevance_skip', username, {
                        'score': gate.score, 'reason': gate.reason, 'dry_run': gate.dry_run,
                    })
                    if gate.skip:
                        return result  # not relevant → skip the whole interaction phase
                elif gate.masked:
                    prefix = "[dry-run] " if gate.dry_run else ""
                    self.logger.info(
                        f"✂️ {prefix}Relevance gate @{username}: masking {', '.join(gate.masked)} "
                        f"(score {score_str})"
                    )
                    emit_step("relevance_gate", action="mask", target=username,
                              masked=list(gate.masked), dry_run=gate.dry_run)
                plan = gate.plan  # enforced plan (unchanged in dry-run)

            # Detect the story ONCE on arrival, BEFORE announcing the plan: the profile header is
            # visible and its avatar content-desc carries the reliable "unseen story" / "non vue"
            # marker (the post-header avatar does NOT). A short settle retry rides out the ring
            # animation (it spins on open, so an immediate check can miss a real story). We only
            # schedule a story phase when a story actually exists, and remember it (`story_available`)
            # so a later phase can open it from the post header too, without re-detecting.
            story_available = bool(plan.do_watch_story) and self.detection_actions.has_unseen_profile_story(
                settle_attempts=3, settle_delay=0.35
            )

            # Le plan a ete tire A L'AVEUGLE, avant d'avoir vu le profil. On sait maintenant ce
            # qu'il offre : confronter les deux AVANT d'annoncer un « Plan final » -- sinon le plan
            # annonce promet des gestes qui n'auront lieu nulle part.
            #
            # Le cas qui a motive ce point : `story_percentage` a 100 fait sortir l'intention
            # « story » a chaque profil, mais 73 % des profils n'en ont pas. Un profil sur cinq
            # recevait donc un FOLLOW et rien d'autre. Le reglage etait honore et sans effet.
            #
            # Les trois modes passent ici, `decide` compris : le plan de l'app est choisi lui aussi
            # avant que le moteur ait vu la story ou la grille, et « jamais de follow seul » vaut
            # pour lui comme pour un plan tire aux des.
            plan, indisponibles = resolve_against_availability(
                plan, story_available=story_available, posts_count=posts_count,
                follow_alone_allowed=allows_follow_alone(config),
            )
            if indisponibles:
                self.logger.info(
                    f"🚫 @{username}: {', '.join(indisponibles)} retire(s) — rien a quoi "
                    f"s'appliquer sur ce profil"
                )
                emit_step("plan_reduced", action="availability", target=username,
                          removed=indisponibles)
                # Un plan vide n'ouvre plus rien : la story ne doit pas etre ouverte non plus.
                if not plan.do_watch_story:
                    story_available = False

            plan_label = "Plan simulé" if decision_dry_run else "Plan final"
            self.logger.info(
                f"{plan_label} @{username}: likes={plan.like_target}, "
                f"follow={'oui' if plan.do_follow else 'non'}, "
                f"commentaires={plan.max_comments if plan.do_comment else 0}, "
                f"story={'oui' if story_available else 'non'}, "
                f"like_story={'oui' if story_available and plan.do_story_like else 'non'}"
            )

            if uses_injected_decision:
                IPCEmitter.emit_action('decision', username, {
                    'likes': plan.like_target,
                    'story': story_available,
                    'story_like': story_available and plan.do_story_like,
                    'follow': plan.do_follow,
                    'comment': plan.max_comments if plan.do_comment else 0,
                    'score': decision_details.get('score'),
                    'reason': decision_details.get('reason') or injected_decision.get('error'),
                    'notes': decision_details.get('notes') or [],
                    'dry_run': decision_dry_run,
                    'ok': bool(injected_decision.get('ok')),
                })

            # Pre-announce the plan to the live copilot (Taktik Agent) BEFORE acting. The story /
            # story-like intentions reflect a story that ACTUALLY exists on the profile (detected
            # just above), NOT merely the rolled probability — so the panel never shows "story +
            # like" on a profile that has no unseen story. Reuses the instagram_action channel
            # (action='plan'); no-op in standalone (no bridge adapter).
            IPCEmitter.emit_action('plan', username, {
                'likes': plan.like_target,
                'posts_count': posts_count or 0,
                'story': story_available,
                'story_like': story_available and plan.do_story_like,
                'follow': plan.do_follow,
                'comment': plan.max_comments if plan.do_comment else 0,
                'dry_run': decision_dry_run,
                'decision_mode': uses_injected_decision,
            })

            # Announcement-only mode is permanent: narrate the exact plan above, then replace it
            # by an empty execution plan. No tap, story open, follow or comment can follow.
            if decision_dry_run:
                plan = empty_interaction_plan()
                story_available = False

            # Human ordering of the header-dependent actions. The story sits right at the top on
            # arrival, so watch it FIRST most of the time; the follow is mixed early/late (a human
            # often follows AFTER browsing the posts). Whatever is deferred to 'end' runs after a
            # humanized scroll back to the top (see PHASE END below).
            story_phase = ('start' if random.random() < 0.75 else 'end') if story_available else None
            follow_phase = ('start' if random.random() < 0.35 else 'end') if plan.do_follow else None

            # === PHASE START — the profile header is visible on arrival ===
            # After each phase that wrote, one look for Instagram's "Try again later": the first
            # refusal ends the run (2026-09-24), never the next action on top of it.
            if story_phase == 'start':
                self._do_watch_story(username, plan, profile_data, result)
                if run_halt.arret_demande():  # the story loop looks after each like itself
                    return result
            if follow_phase == 'start':
                tapped = self._do_follow(username, plan, profile_data, result)
                if tapped and self._stop_if_action_blocked(username, 'follow'):
                    return result

            # === LIKE / COMMENT ===
            should_like = plan.like_target > 0
            should_comment = plan.do_comment
            min_likes = config.get('min_likes_per_profile', 1)

            if should_like or should_comment:
                likes_result = self.like_business.like_profile_posts(
                    username,
                    max_likes=plan.like_target if should_like else 0,
                    config={'randomize_order': True},
                    should_comment=should_comment,
                    custom_comments=config.get('custom_comments', []),
                    max_comments=plan.max_comments,
                    navigate_to_profile=False,
                    profile_data=profile_data,
                    should_like=should_like,
                    # Live counters tick per gesture: the like loop lives inside
                    # LikeOrchestration, which owns a DIFFERENT stats manager, so it reports
                    # each landed like/comment back through these callbacks instead.
                    on_like=lambda: self._count_live('likes'),
                    on_comment=lambda: self._count_live('comments'),
                )
                if likes_result:
                    result['likes'] = likes_result.get('posts_liked', 0)
                    result['comments'] = likes_result.get('posts_commented', 0)
                    if likes_result.get('technical_failure'):
                        result['technical_failure'] = True
                        result['failure_stage'] = likes_result.get('failure_stage')
                    # The walk left the profile before any gesture on a post (sexual content, said by
                    # the AI): no story nor follow of the end phase on it either.
                    if likes_result.get('left_profile'):
                        result['left_profile'] = likes_result['left_profile']

                    # The min-likes threshold ONLY gates whether the like counts as an
                    # interaction (e.g. a profile with too few posts in a like workflow).
                    # It must NEVER short-circuit the follow/story blocks below — those
                    # are independent interactions. Previously an early `return` here meant
                    # that whenever a like yielded 0 (no posts / broken selector), the bot
                    # also skipped follow AND story watching on EVERY workflow using this
                    # engine (target, hashtag, post_url, feed, notifications).
                    like_meets_threshold = (not should_like) or result['likes'] >= min_likes
                    if should_like and not like_meets_threshold:
                        pourquoi = why_like_fell_short(
                            technical_failure=bool(likes_result.get('technical_failure')),
                            failure_stage=likes_result.get('failure_stage'),
                            posts_count=posts_count,
                            min_likes=min_likes,
                            likes_refused=likes_result.get('likes_refused', 0),
                            already_liked=likes_result.get('already_liked', 0),
                            passed_by_draw=likes_result.get('passed_by_draw', 0),
                            posts_seen=likes_result.get('unique_posts_seen'),
                            posts_excluded=likes_result.get('posts_excluded', 0),
                        )
                        self.logger.info(
                            f"⏭️ @{username}: only {result['likes']}/{min_likes} min likes — "
                            f"{pourquoi}; like won't count, still evaluating follow/story"
                        )

                    if (like_meets_threshold and result['likes'] > 0) or result['comments'] > 0:
                        result['actually_interacted'] = True

                    # IPC event for likes (so frontend WorkflowAnalyzer can track)
                    if like_meets_threshold and result['likes'] > 0:
                        self._emit_like_event(username, result['likes'], profile_data)

                    # Telemetry: a comment was actually posted on this profile (so the Lab
                    # metrics show comments, not just keystrokes).
                    if result.get('comments', 0) > 0:
                        emit_step("comment", action="posted", target=username, count=result['comments'])

                # The like loop looks after each like and comment itself (LikeOrchestration):
                # a refusal there has set the run's lock. No second dump here.
                if run_halt.arret_demande():
                    return result

            # The like/comment phase taps the post action bar, where the SHARE button sits next to
            # comment — a mis-tap there opens the Direct share sheet, which would block the
            # follow/story phase that follows. Clear any such stray modal before continuing so the
            # rest of the profile still runs (proactive counterpart to the time-based watchdog).
            self._recover_from_blocking_modal(username, context="after like/comment")

            # === PHASE END — header-dependent actions, after a state-aware return to the top ===
            # Back-navigation often restores a usable header/action-bar immediately. Only gesture
            # when the exact deferred affordance is still absent, and stop as soon as it appears.
            # A profile the walk left (`left_profile`, said by the walk) gets none: what the start phase
            # did stays done.
            if (story_phase == 'end' or follow_phase == 'end') and not result.get('left_profile'):
                if should_like or should_comment:
                    self._ensure_profile_header_actions_visible(
                        needs_story=story_phase == 'end',
                        needs_follow=follow_phase == 'end',
                    )
                if story_phase == 'end':
                    self._do_watch_story(username, plan, profile_data, result)
                    if run_halt.arret_demande():  # the story loop looks after each like itself
                        return result
                if follow_phase == 'end':
                    tapped = self._do_follow(username, plan, profile_data, result)
                    if tapped and self._stop_if_action_blocked(username, 'follow'):
                        return result

            # Final sweep before leaving: never hand the next profile a screen with a blocking modal
            # still open (a stray share sheet here would poison the next profile's navigation).
            self._recover_from_blocking_modal(username, context="leaving profile")

            return result

        except Exception as e:
            self.logger.error(f"Error performing interactions on @{username}: {e}")
            return result

    def _stop_if_action_blocked(self, username: str, action: str) -> bool:
        """After a write: is Instagram refusing it ("Try again later")? True means stop acting.

        The one look (`ui/detectors/action_block.py`); the detector sets the run's lock itself,
        so every loop stops at its next `should_continue`.
        """
        return look_for_action_block(detector_of(self), after=action, target=username)

    def _profile_header_actions_visible(
        self,
        *,
        needs_story: bool = False,
        needs_follow: bool = False,
    ) -> bool:
        """Prove that every deferred profile-header action is currently usable."""
        checks = []

        if needs_story:
            try:
                checks.append(bool(self.detection_actions.has_unseen_profile_story(
                    settle_attempts=1,
                    settle_delay=0.0,
                )))
            except Exception as exc:
                self.logger.debug(f"Deferred story visibility check failed: {exc}")
                checks.append(False)

        if needs_follow:
            try:
                state = self.click_actions.get_follow_button_state()
                checks.append(state in self._VISIBLE_PROFILE_RELATION_STATES)
            except Exception as exc:
                self.logger.debug(f"Deferred follow visibility check failed: {exc}")
                checks.append(False)

        return all(checks) if checks else True

    def _ensure_profile_header_actions_visible(
        self,
        *,
        needs_story: bool = False,
        needs_follow: bool = False,
        max_attempts: int = 3,
    ) -> bool:
        """Return toward the profile header only until the deferred actions are visible."""
        reached = self.scroll_actions.scroll_to_top(
            max_attempts=max_attempts,
            stop_condition=lambda: self._profile_header_actions_visible(
                needs_story=needs_story,
                needs_follow=needs_follow,
            ),
        )
        if not reached:
            self.logger.warning(
                "Profile header actions still unavailable after bounded recovery "
                f"(story={needs_story}, follow={needs_follow})"
            )
        return reached

    def _do_follow(self, username, plan, profile_data, result) -> bool:
        """Follow the user if planned and not already following/requested. Needs the profile HEADER
        visible (call only from a phase where the header is on screen). Idempotent within a profile
        via the result['follows'] guard. True once `follow_user` was called, landed or not (it
        does not say whether it found the button): a refused follow is exactly the one to look
        for a block after."""
        if not plan.do_follow or result.get('follows'):
            return False
        follow_state = (profile_data or {}).get('follow_button_state', 'unknown')
        if follow_state in ('following', 'requested'):
            self.logger.info(f"⏭️ Already following @{username} (button: {follow_state}) - skipping follow")
            return False
        if self.click_actions.follow_user(username):
            result['follows'] = 1
            result['actually_interacted'] = True
            self.logger.info(f"✅ Followed @{username}")
            self._count_live('follows')
            self._record_action(username, 'FOLLOW', 1)
            # Feed the SESSION counter too (like/comment already do): should_continue gates
            # total_follows_limit on session counters, and this was the only action path that
            # never incremented it — the per-session follow cap was structurally unenforced
            # (runs showed follows=0/7 while 4 real follows had landed).
            try:
                session = getattr(self, 'session_manager', None)
                if session:
                    session.record_action('follow_user', success=True, source=username)
            except Exception as exc:
                self.logger.debug(f"Follow session counter increment failed: {exc}")
            self._emit_follow_event(username, profile_data)
            emit_step("follow", action="button", target=username)
            self._handle_follow_suggestions_popup()
        return True

    def _do_watch_story(self, username, plan, profile_data, result) -> None:
        """Watch the profile's unseen story if planned and not already watched this profile. Needs
        the profile HEADER (avatar story ring) visible."""
        if not plan.do_watch_story or result.get('stories'):
            return
        story_result = self._view_stories_on_current_profile(
            username,
            do_story_like=plan.do_story_like,        # like count resolved at open (∝ slides)
            max_story_likes=plan.max_story_likes,    # hard ceiling on the proportional count
            fallback_like_slot=plan.story_like_slot, # used only if the slide count is unreadable
            max_stories=plan.max_story_slides,
        )
        if story_result:
            result['stories'] = story_result.get('stories_viewed', 0)
            result['stories_liked'] = story_result.get('stories_liked', 0)
            if result['stories'] > 0:
                result['actually_interacted'] = True
                # IPC event for stories (live panel + WorkflowAnalyzer), mirroring like/follow.
                self._emit_story_event(username, result['stories'], result['stories_liked'], profile_data)
                emit_step("story", action="watch", target=username,
                          watched=result['stories'], liked=result['stories_liked'])

    def _read_story_slide_total(self) -> int:
        """Best-effort number of slides in the just-opened story (0 = unknown).

        Tries the viewer's 'story X of Y' content-desc (get_story_count_from_viewer); if that
        doesn't parse (FR content-desc, clone APK), falls back to the segment-bar count in the
        viewer metadata. Returns 0 when neither is available — the caller then keeps the safe
        ≤1 like fallback. Never raises."""
        try:
            _, total = self.detection_actions.get_story_count_from_viewer()
            if total and total > 0:
                return int(total)
        except Exception:
            pass
        try:
            meta = self.detection_actions.get_story_viewer_metadata()
            total = (meta or {}).get('total_stories', 0)
            # One generic progress container is ambiguous: it often represents the
            # whole segmented bar, not one slide. Treat only multiple metadata nodes as
            # a count; an explicit parsed "1 of 1" above remains authoritative.
            if total and total > 1:
                return int(total)
        except Exception:
            pass
        return 0

    def _view_stories_on_current_profile(
        self, username: str, do_story_like: bool = False, max_story_likes: int = 3,
        fallback_like_slot: int = -1, max_stories: int = 3
    ) -> Optional[Dict[str, int]]:
        """View stories when already on a profile page. No navigation.

        Story-likes are PROPORTIONAL to the number of slides the story has (read at open):
        a human leaves a couple of likes on a long story, none/one on a short one — never
        all of them. The like count + the (varied, distinct) slots to like are resolved once
        the slide total is known. If the slide count can't be read (older/clone APK, FR
        content-desc), we fall back to AT MOST ONE like at `fallback_like_slot` — the prior
        safe behaviour, so there's no regression."""
        try:
            if not self.detection_actions.has_stories():
                return None

            if not self.click_actions.click_story_ring():
                return None

            self._human_like_delay('story_load')

            # Resolve how many slides to like from the real slide total (known at open).
            like_slots = set()
            want_like = False
            if do_story_like:
                slides_total = self._read_story_slide_total()
                if slides_total > 0:
                    # We can only like slides we actually watch: bound the proportional count
                    # and the sampled slots to the watch budget (max_stories).
                    watchable = min(slides_total, max_stories)
                    # Story-like is enabled here (do_story_like) -> like AT LEAST one watched slide
                    # (toggling "Like a story" ON means we like at least one of the story we watch),
                    # and proportionally MORE on longer stories. The proportional sampler alone can
                    # return 0 on a short story, which read as "watched but never liked".
                    count = max(1, sample_story_like_count(watchable, max_story_likes))
                    like_slots = set(sample_story_like_slots(watchable, count))
                    want_like = bool(like_slots)
                    self.logger.debug(
                        f"Story @{username}: {slides_total} slides (watch {watchable}) → "
                        f"like {len(like_slots)} at slots {sorted(like_slots)}"
                    )
                else:
                    # Unknown slide count → safe legacy fallback: at most one like.
                    if fallback_like_slot >= 0:
                        like_slots = {fallback_like_slot}
                        want_like = True

            stories_viewed = 0
            stories_liked = 0
            # Real time of each watched/liked slide — the DB write is batched after the
            # viewer closes, so without these all rows share one insert-time second.
            watch_times = []
            story_like_times = []

            # Ce qu'on regarde en arrivant sur la slide, pour savoir en repartant si c'est
            # encore la meme. Une story dure de 2,5 s a 27 s (mesure du 2026-09-07, 19 durees) :
            # une attente de 2 a 5 s tombe donc parfois APRES la fin de la slide, et le tap qui
            # suivait en sautait alors une sans que personne le voie.
            avant = observe_slide(self.device)
            incertitudes = 0
            # Un tour repris sur un doute ne compte pas une seconde slide : rien ne prouve
            # qu'on en a change. Compter serait exactement le « bot qui invente ».
            deja_comptee = False

            # La borne porte sur les slides VUES, pas sur les tours de boucle : un tour repris
            # sur un doute ne doit pas manger le budget. La marge garde une fin garantie meme si
            # chaque slide demandait une reprise (mesure sur appareil : 3 doutes sur 8 tours).
            for _tour in range(max_stories * 2 + 2):
                if stories_viewed >= max_stories:
                    break
                if not self.detection_actions.is_story_viewer_open():
                    break
                idx = stories_viewed

                scale_provider = getattr(self, "_behavior_reading_scale", None)
                dwell_scale = (float(scale_provider("story_view"))
                               if callable(scale_provider) else 1.0)
                view_duration = story_dwell(random.uniform(2, 5) * dwell_scale)
                time.sleep(view_duration)
                if not deja_comptee:
                    stories_viewed += 1
                    watch_times.append(self._action_timestamp())
                    self._count_live('stories_watched')
                deja_comptee = False

                # A-t-elle defile toute seule pendant qu'on la regardait ?
                apres = observe_slide(self.device)
                # Ne rien savoir n'est pas un evenement : on retombe alors exactement sur le
                # comportement d'avant (regarder, puis taper).
                verdict = compare_slides(avant, apres) if apres is not None else 'same'
                if verdict == 'gone':
                    emit_step("story", action="ended_alone", target=username, slide=idx + 1)
                    self.logger.debug(f"Story @{username}: terminee seule apres la slide {idx + 1}")
                    break
                if verdict == 'advanced':
                    # Elle a avance sans nous : taper ferait sauter la slide sur laquelle on
                    # vient d'arriver. On prend la nouvelle comme reference et on la regarde.
                    emit_step("story", action="advanced_alone", target=username, slide=idx + 1)
                    self.logger.debug(f"Story @{username}: slide {idx + 1} passee seule, pas de tap")
                    avant = apres
                    incertitudes = 0
                    continue
                if verdict == 'unsure' and incertitudes == 0:
                    # L'image a change mais rien ne le prouve (une video bouge aussi). On laisse
                    # passer UN tour plutot que de taper sur une slide peut-etre deja partie ;
                    # au tour suivant on tape, pour ne pas rester bloque sur une video animee.
                    incertitudes += 1
                    deja_comptee = True
                    avant = apres
                    continue
                incertitudes = 0
                avant = apres

                # Like this slide if it's one of the planned (varied) slots.
                if want_like and idx in like_slots:
                    try:
                        if self.click_actions.like_story():
                            stories_liked += 1
                            story_like_times.append(self._action_timestamp())
                            self._count_live('story_likes')
                            self.logger.debug(f"Story slide #{idx + 1} liked")
                    except Exception:
                        pass
                    # "Try again later" right after this like, before the next tap: the first
                    # refusal ends the story here.
                    if self._stop_if_action_blocked(username, 'story like'):
                        break

                has_next = self.nav_actions.navigate_to_next_story()
                avant = observe_slide(self.device) if has_next else avant
                # Safety net: should an advance tap still land on an interactive sticker (countdown,
                # poll…), it opens a consumption sheet OVER the story — back out of it so the story
                # flow isn't blocked (the advance itself already steers around such stickers).
                self._recover_from_blocking_modal(username, context="story")
                if not has_next:
                    # Filet, et il vient AVANT le like de secours : entre la garde de
                    # `navigate_to_next_story` et l'injection du tap, la story peut se terminer.
                    # Le tap tombe alors sur le profil, dans la bande qui porte la GRILLE, et
                    # ouvre une publication -- liker la, ce serait liker ce post-la.
                    # Mesure du 08/09 : le correctif a fait tomber les pertes de grille de 2,2-3,2 %
                    # a 1,2 % des profils, et les six qui restent suivent TOUTES une story. Cette
                    # course-la est incompressible ; ce qui se rattrape, c'est l'ecran ou elle
                    # nous laisse.
                    sorti_sur_une_publication = False
                    try:
                        if self.detection_actions.is_on_post_screen():
                            self.logger.debug(
                                f"Story @{username}: le tap final a ouvert une publication — retour")
                            emit_step("story", action="post_opened_by_tap", target=username)
                            self.device.press("back")
                            self._human_like_delay("navigation")
                            sorti_sur_une_publication = True
                    except Exception:
                        pass

                    # Last slide: if likes were planned but none landed yet (story shorter
                    # than the sampled slots), leave a single like here so a planned
                    # story-like still happens. Jamais apres un retour de publication : la
                    # visionneuse n'est plus la, et ce like partirait sur le profil.
                    if want_like and stories_liked == 0 and not sorti_sur_une_publication:
                        try:
                            if self.click_actions.like_story():
                                stories_liked += 1
                                story_like_times.append(self._action_timestamp())
                                self._count_live('story_likes')
                                self.logger.debug(f"Story last slide (#{idx + 1}) liked (fallback)")
                        except Exception:
                            pass
                        self._stop_if_action_blocked(username, 'story like')
                    break

            # Back to profile — robust close: swipe-down (a back press is unreliable
            # and can leave the viewer open, which then makes the followers-list
            # recovery overshoot to the target profile and re-scroll from the top).
            # Fall back to back only if the viewer is still open. Mirrors StoryBusiness.
            # Instagram often auto-closes the viewer when the last slide ends. A blind
            # swipe-down at that point lands on the profile and triggers pull-to-refresh,
            # temporarily removing the grid before the post phase. Dismiss only while the
            # viewer is still proven open, then verify the gesture before using Back.
            close_if_open = getattr(self.click_actions, "close_story_if_open", None)
            if callable(close_if_open):
                close_if_open(self.detection_actions)
            elif self.detection_actions.is_story_viewer_open():
                self.click_actions.close_story()
                if self.detection_actions.is_story_viewer_open():
                    self.device.press('back')
            self._human_like_delay('navigation')

            if stories_viewed > 0:
                self._record_action(username, 'STORY_WATCH', stories_viewed, timestamps=watch_times)
                if stories_liked > 0:
                    self._record_action(username, 'STORY_LIKE', stories_liked, timestamps=story_like_times)
                self.logger.debug(f"{stories_viewed} stories viewed, {stories_liked} liked")
                return {'stories_viewed': stories_viewed, 'stories_liked': stories_liked}

            return None

        except Exception as e:
            self.logger.error(f"Error viewing stories @{username}: {e}")
            return None

    def _emit_follow_event(self, username: str, profile_data: Dict[str, Any] = None):
        """Send IPC follow event to frontend for WorkflowAnalyzer."""
        pd = profile_data or {}
        IPCEmitter.emit_follow(username, success=True, profile_data={
            # A counter not read (None, or absent from the read) is null, never 0.
            "followers_count": pd.get('followers_count'),
            "following_count": pd.get('following_count'),
            "posts_count": pd.get('posts_count')
        } if profile_data else None)

    def _emit_like_event(self, username: str, likes_count: int, profile_data: Dict[str, Any] = None):
        """Send IPC like event to frontend for WorkflowAnalyzer."""
        pd = profile_data or {}
        IPCEmitter.emit_like(username, likes_count=likes_count, profile_data={
            # A counter not read (None, or absent from the read) is null, never 0.
            "followers_count": pd.get('followers_count'),
            "following_count": pd.get('following_count'),
            "posts_count": pd.get('posts_count')
        } if profile_data else None)

    def _emit_story_event(self, username: str, stories_watched: int, stories_liked: int,
                          profile_data: Dict[str, Any] = None):
        """Send IPC story event to frontend for the live panel & WorkflowAnalyzer."""
        pd = profile_data or {}
        IPCEmitter.emit_story(username, stories_watched=stories_watched, stories_liked=stories_liked, profile_data={
            # A counter not read (None, or absent from the read) is null, never 0.
            "followers_count": pd.get('followers_count'),
            "following_count": pd.get('following_count'),
            "posts_count": pd.get('posts_count')
        } if profile_data else None)

    # NOTE: the former `_interact_with_user` — a full duplicate of nav -> extract -> private
    # -> filter -> interact — was REMOVED. It was a dead path: its only caller resolves,
    # through the method resolution order, to the notifications override, which goes
    # through the shared per-profile pipeline.
    # The duplicate short-circuited that pipeline, and therefore the RELATIONSHIP guard
    # too. Every profile handling must go through the shared pipeline, which is the
    # single source of the skip decision.
