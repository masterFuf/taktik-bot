"""Feed workflow orchestration.

Internal structure:
- post_actions.py         — Post-level actions (like, comment, detect, scroll, metadata)
- suggestions.py          — "Follow suggestions" mode (netego carousel -> Discover people)
- suggestions_parsing.py  — Pure XML-dump parsers for both suggestion surfaces
- user_interactions.py    — User-level interactions (navigate to profile, like/follow/story, DB records)
"""

import time
import random
from typing import Dict, List, Any, Optional
from loguru import logger

from taktik.core.ai.comments.double_lock import post_needs_decision
from taktik.core.shared.diagnostics import run_halt
from taktik.core.social_media.instagram.workflows.common.likers_base import LikersWorkflowBase
from taktik.core.social_media.instagram.workflows.common.interaction_config import merge_operator_config
from taktik.core.social_media.instagram.workflows.common.session import stop_reasons
from taktik.core.social_media.instagram.actions.base.stats import create_workflow_stats
from taktik.core.social_media.instagram.actions.base.ipc import IPCEmitter
from taktik.core.social_media.instagram.services.comment.prepared import PreparedComment
from taktik.core.social_media.instagram.workflows.automation.feed.post_actions import FeedPostActionsMixin
from taktik.core.social_media.instagram.workflows.automation.feed.suggestions import FeedSuggestionsMixin
from taktik.core.social_media.instagram.workflows.automation.feed.suggestions_visit import DiscoverSuggestionsVisitMixin


class FeedBusiness(FeedPostActionsMixin, DiscoverSuggestionsVisitMixin,
                   FeedSuggestionsMixin, LikersWorkflowBase):
    """Business logic for interacting with users from the home feed.

    Base swapped from `BaseBusinessAction` to `LikersWorkflowBase`, which only ADDS the
    likers-walking loop to the same class (checked: no method of it collides with the feed
    mixins). That loop is what `interact_with_post_likers` needs, and re-implementing a
    second one here is exactly the duplication this project keeps paying for.
    """

    # Consecutive "filler" advances (only ads/suggestions) before the followed feed is
    # considered exhausted. Mirrors the human crawl's session policy (feed-scroll #25).
    _TAIL_FILLER_RUNS = 2

    # What a likers walk counts and the run adds up (`_engage_post_likers`).
    _LIKERS_WALK_COUNTS = (
        'users_found', 'users_interacted', 'profiles_visited', 'profiles_filtered', 'skipped',
        'already_processed', 'already_filtered', 'likes_made', 'follows_made',
        'comments_made', 'stories_watched', 'stories_liked', 'errors',
    )

    def __init__(self, device, session_manager=None, automation=None):
        super().__init__(device, session_manager, automation, "feed", init_business_modules=True)
        
        from taktik.core.social_media.instagram.workflows.automation.workflow_defaults import FEED_DEFAULTS
        from taktik.core.social_media.instagram.ui.selectors.surfaces.feed import FEED_SELECTORS
        self.default_config = {**FEED_DEFAULTS}
        
        # Sélecteurs centralisés (depuis selectors.py)
        self._feed_sel = FEED_SELECTORS
        # Backward-compatible dict wrapper for existing code
        self._feed_selectors = {
            'feed_post_container': self._feed_sel.post_container,
            'post_author_username': self._feed_sel.post_author_username,
            'sponsored_indicators': self._feed_sel.sponsored_indicators,
            'reel_indicators': self._feed_sel.reel_indicators,
            'likes_count_button': self._feed_sel.likes_count_button,
        }
    
    def _advance_to_next_post(self, skip_ads: bool, skip_suggested: bool,
                              on_ad=None) -> Dict[str, Any]:
        """One human advance to the next real post via the shared crawl.

        Replaces the old fixed ~50% swipe (`_scroll_to_next_post`): a decisive flick/drag
        that coasts, skips ads/suggestions, stops once the engagement bar is in view and
        frames the post at the top. Returns the scroll result dict (`on_feed`, `filler_run`,
        `ads_skipped`, `suggested_skipped`, ...); on error a safe off-feed result so the
        caller stops cleanly.

        `on_ad` (opt-in) is handed straight to the crawl, which calls it while a sponsored
        post is still on screen — see `ad_capture`.
        """
        try:
            return self.scroll_actions.scroll_feed_to_next_post(
                skip_ads=skip_ads, skip_suggested=skip_suggested, on_ad=on_ad
            )
        except Exception as e:
            self.logger.debug(f"Feed advance error: {e}")
            return {'on_feed': False}

    def _leaves_on_stop(self) -> bool:
        """The run's latch (a block seen anywhere, a lost phone or network), read where the loop
        decides to go on. This loop once never read it, and kept liking after Instagram said stop
        (2026-09-24)."""
        if run_halt.arret_demande():
            self.logger.warning("⛔ Run stop requested — leaving the feed")
            return True
        return False

    def _count_interacted_account(self, username: str, stats: Dict[str, Any]) -> bool:
        """The Feed's one rule for the accounts it interacted with: each counts once.

        An account is interacted with when the Feed likes or comments one of its posts, or visits it
        and acts there (decision of 2026-10-18; until then the author of a liked post was not
        counted, and the card of a Feed run showed 0 accounts interacted with). Counted once however
        many of its posts the session engages or visits, the way the action ledger counts it: one
        LIKE row per post, filed under its author, and the session's engaged profiles are the
        distinct ones (`InteractionRepository.get_session_stats`). The run's dict
        (`users_interacted`, which the runner adds to the session's interactions) and the live
        snapshot (`profiles_interacted`) move together. Visiting is not counted here.

        The set lives on this instance, the session's FeedBusiness (`_get_feed_business`), so a
        session that runs the Feed step again does not count an author twice either. Like a PHP
        service holding an array of usernames for the request. Returns True for an account counted
        now.
        """
        accounts = getattr(self, '_interacted_accounts', None)
        if accounts is None:
            accounts = self._interacted_accounts = set()
        if username in accounts:
            return False
        accounts.add(username)
        stats['users_interacted'] = stats.get('users_interacted', 0) + 1
        self.stats_manager.increment('profiles_interacted')
        return True

    def _count_judgement(self, author: str, judged: Optional[PreparedComment], stats: Dict[str, Any]) -> None:
        """The pass's account of the first lock on its posts: judged, kept, refused (by the first lock's
        stage, a `CommentSkipStage` of the contract), in the run's dict and the live snapshot. A post
        planned for a gesture on a run without a judge is counted apart, never as judged."""
        if judged is None:
            self.logger.warning(f"No AI judge on this run: @{author}'s post gets no gesture")
            stats['posts_unjudged'] = stats.get('posts_unjudged', 0) + 1
            return
        stats['posts_judged'] = stats.get('posts_judged', 0) + 1
        self.stats_manager.increment('posts_judged')
        if judged.skip_stage is None:
            stats['posts_kept'] = stats.get('posts_kept', 0) + 1
            self.stats_manager.increment('posts_kept')
            return
        stats['posts_refused'] = stats.get('posts_refused', 0) + 1
        self.stats_manager.increment('posts_refused')
        refusals = stats.setdefault('refusals', {})
        refusals[judged.skip_stage] = refusals.get(judged.skip_stage, 0) + 1
        self.logger.info(f"⏭️ @{author}: post refused by the AI ({judged.skip_stage}): no like, no comment")

    def _engage_post_author(self, username: str, config: Dict[str, Any],
                            stats: Dict[str, Any]) -> bool:
        """Visit the author of the post we just engaged, interact, come back to the feed.

        This is where `follow_percentage` and `story_watch_percentage` finally mean
        something: both were in the catalogue and read by nobody, because the feed workflow
        never left the feed. A feed post carries no Follow button and no story ring — the
        author's PROFILE does, so reaching them requires the visit.

        Delegates to `_perform_interactions_on_profile`, the same engine target, hashtag and
        post_url use: probabilities, caps, telemetry and the AI hooks are shared rather than
        re-implemented for the feed. Returns True when something was actually done.
        """
        try:
            self.logger.info(f"👤 Visiting the post author @{username}")
            if not self.nav_actions.navigate_to_profile(username):
                self.logger.debug(f"Could not reach @{username}")
                return False

            profile_data = self.profile_business.get_complete_profile_info(
                username, navigate_if_needed=False,
            )
            # A visit, acted on or not (`PROFILES_VISITED` of the contract): the author visit applies
            # no filter, so every profile reached counts, in the session's counters and the run's
            # figures, as the likers walk counts its rows.
            self.stats_manager.increment('profiles_visited')
            stats['profiles_visited'] = stats.get('profiles_visited', 0) + 1
            result = self._perform_interactions_on_profile(username, config, profile_data=profile_data)
            if result.get('actually_interacted'):
                # Interacted with once: the author whose post was just liked is already counted
                # (`_count_interacted_account`), the visit does not count them again.
                self._count_interacted_account(username, stats)

            stats['likes_made'] += result.get('likes', 0)
            stats['follows_made'] = stats.get('follows_made', 0) + result.get('follows', 0)
            stats['comments_made'] += result.get('comments', 0)
            stats['stories_watched'] = stats.get('stories_watched', 0) + result.get('stories', 0)
            stats['stories_liked'] = stats.get('stories_liked', 0) + result.get('stories_liked', 0)
            return bool(result.get('actually_interacted'))
        except Exception as exc:
            self.logger.debug(f"Author engagement failed: {exc}")
            return False
        finally:
            # Hand the feed back: the loop's next advance assumes we are on it, and a crawl that
            # starts from a profile page walks somebody else's posts. After a stop, no gesture.
            try:
                run_halt.ranger_sauf_arret(self.nav_actions.navigate_to_home, "the way back to the feed")
            except Exception as exc:
                self.logger.debug(f"Could not return to the feed: {exc}")

    def _engage_post_likers(self, config: Dict[str, Any], stats: Dict[str, Any]) -> None:
        """Open the likers of the post on screen and walk them, then come back to the feed.

        Same loop as the hashtag and post_url workflows (`_interact_with_likers_list`), which
        is why this class now extends `LikersWorkflowBase`: the feed had no way to reach it,
        and a second implementation of "walk a likers sheet" is exactly the duplication this
        project keeps paying for.

        The loop runs on a count of its own, added to the run's afterwards: its budget is per
        post (`max_likers_per_post`), and on the run's count, which already held the author
        visits and the likers of the previous posts, it was spent before the first liker of
        the next post.
        """
        post_stats = create_workflow_stats('feed')
        try:
            if not self._open_likers_popup(is_reel=self._is_reel_post()):
                self.logger.debug("No likers sheet on this post")
                return

            budget = int(config.get('max_likers_per_post', 5) or 5)
            self.logger.info(f"👥 Walking the post likers (up to {budget})")
            self._interact_with_likers_list(
                stats=post_stats,
                effective_config={**config, 'source': 'feed'},
                max_interactions=budget,
                source_type='FEED',
                source_name='feed',
            )
        except Exception as exc:
            self.logger.debug(f"Likers engagement failed: {exc}")
        finally:
            for key in self._LIKERS_WALK_COUNTS:
                stats[key] = stats.get(key, 0) + post_stats.get(key, 0)
            try:
                run_halt.ranger_sauf_arret(self.nav_actions.navigate_to_home, "the way back to the feed")
            except Exception as exc:
                self.logger.debug(f"Could not return to the feed: {exc}")

    def interact_with_feed(self, config: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        Interact with users from the feed.
        
        Args:
            config: workflow configuration
            
        Returns:
            Dict of statistics
        """
        # The operator's settings win in either spelling (percentage or probability), as in
        # the hashtag and post URL workflows: see `merge_operator_config`.
        effective_config = merge_operator_config(self.default_config, config)

        stats = create_workflow_stats('feed')
        
        try:
            self.logger.info("📱 Starting feed workflow")
            self.logger.info(f"Max interactions: {effective_config['max_interactions']}")
            self.logger.info(f"Max posts to check: {effective_config['max_posts_to_check']}")
            
            # Navigate to the feed
            if not self.nav_actions.navigate_to_home():
                self.logger.error("Failed to navigate to home feed")
                stats['errors'] += 1
                return stats
            
            time.sleep(2)

            # Suggestions-only run: this is NOT about engaging our own feed, it is
            # about finding the suggestions carousel. No like, no comment,
            # no story: scroll until the carousel is found, follow, and stop.
            if (effective_config.get('follow_suggestions', False)
                    and effective_config.get('suggestions_only', False)):
                self.logger.info("Suggestions-only run: no feed engagement")
                run_result = self.run_suggestions_only(effective_config)
                stats['suggestion_follows'] = run_result.get('follows', 0)
                stats['follows_made'] = run_result.get('follows', 0)
                stats['users_interacted'] = run_result.get('follows', 0)
                stats['success'] = True
                self.logger.info(
                    f"Suggestions-only run finished: {run_result.get('follows', 0)} follow(s) "
                    f"after {run_result.get('carousel_scrolls', 0)} scroll(s), "
                    f"stop={run_result.get('stop_reason')}"
                )
                return stats

            if effective_config.get('view_feed_stories', False):
                self.logger.info("Viewing friends' stories from feed tray")
                story_result = self.story_business.view_feed_stories({
                    'max_feed_profiles': effective_config.get('max_feed_story_profiles', 5),
                    'max_stories_per_profile': effective_config.get('max_stories_per_profile', 3),
                    'view_duration_range': effective_config.get('story_view_duration_range', (2, 6)),
                    'like_probability': effective_config.get('story_like_percentage', 0) / 100,
                    'reaction_probability': effective_config.get('feed_story_reaction_percentage', 0) / 100,
                    'reaction': effective_config.get('feed_story_reaction', 'laugh'),
                    'reaction_index': effective_config.get('feed_story_reaction_index'),
                })
                stats['stories_watched'] += story_result.get('stories_viewed', 0)
                stats['stories_liked'] += story_result.get('stories_liked', 0)
                stats['story_reactions'] = story_result.get('stories_reacted', 0)
                stats['errors'] += story_result.get('errors', 0)

                if not self.nav_actions.navigate_to_home():
                    self.logger.warning("Could not return to home after feed stories")
                time.sleep(1)
            
            # Simplified mode: like the posts directly in the feed
            if effective_config.get('like_posts_directly', True):
                self.logger.info("📱 Direct like mode: liking posts in feed")
                
                if self.session_manager:
                    self.session_manager.start_interaction_phase()
                
                posts_liked = 0
                posts_checked = 0

                # Human crawl toggles (browse_feed-equivalent, driven here so the workflow
                # keeps its like/comment orchestration). The gesture + content-aware dwell
                # live in the shared/atomic layer; the workflow only consumes them.
                skip_ads = effective_config.get('skip_ads', True)
                skip_suggested = effective_config.get('skip_suggested', True)
                read_captions = effective_config.get('read_captions', True)
                browse_carousels = effective_config.get('browse_carousels', True)
                min_likes = effective_config.get('min_post_likes', 0)
                max_likes = effective_config.get('max_post_likes', 0)
                # These three settings existed in the catalog without ANY code reading
                # them: the front could send them and nothing happened. They act
                # now, and keep their historical values by default.
                skip_reels = effective_config.get('skip_reels', False)
                visit_author = effective_config.get('interact_with_post_author', False)
                visit_likers = effective_config.get('interact_with_post_likers', False)
                filler_streak = 0

                # Ad harvesting (opt-in). The crawl already recognises sponsored posts to
                # skip them; this keeps what it recognised instead of throwing it away.
                # Built once per run, and only when asked — the callback stays None
                # otherwise, so the crawl behaves exactly as before.
                on_ad = None
                if effective_config.get('capture_ads', False):
                    from taktik.core.social_media.instagram.workflows.automation.feed.ad_capture import make_ad_capturer
                    on_ad = make_ad_capturer(
                        self.device,
                        account_id=getattr(self.automation, 'active_account_id', None)
                        if self.automation else None,
                    )
                    self.logger.info("Ad capture: ON (sponsored posts met will be recorded)")

                # Suggestions-follow mode: the carousel is watched for during the scroll
                # so the run can leave for the discovery screen, follow in bulk,
                # then come back to the feed.
                follow_suggestions = effective_config.get('follow_suggestions', False)
                suggestion_passes_left = (
                    int(effective_config.get('max_suggestion_passes', 1) or 0)
                    if follow_suggestions else 0
                )
                # Say it out loud. A run log with NO trace of this mode cannot be told apart
                # from one where it was off — that ambiguity cost a QA round.
                self.logger.info(
                    f"Suggestions mode: {'armed' if suggestion_passes_left > 0 else 'off'}"
                    + (f" ({suggestion_passes_left} pass(es), "
                       f"max {effective_config.get('max_suggestion_follows', 0)} follow(s))"
                       if suggestion_passes_left > 0 else "")
                )

                while (posts_liked < effective_config['max_interactions'] and
                       posts_checked < effective_config['max_posts_to_check']):

                    if self._leaves_on_stop():
                        break

                    posts_checked += 1
                    stats['posts_checked'] += 1

                    self.logger.info(f"📱 Post {posts_checked}/{effective_config['max_posts_to_check']} (liked: {posts_liked})")

                    # The human crawl already skips ads/suggestions when advancing; this only
                    # guards the very first on-screen post (we navigated home, never crawled to it).
                    process_post = True
                    if skip_ads and self._is_sponsored_post():
                        self.logger.debug("⏭️ Skipping sponsored post")
                        stats['posts_skipped_ads'] += 1
                        process_post = False

                    # A reel is watched, not browsed: an operator who ticks this wants to
                    # engage posts, not be captured by the viewer.
                    if process_post and skip_reels and self._is_reel_post():
                        self.logger.debug("⏭️ Skipping reel")
                        stats['posts_skipped_reels'] = stats.get('posts_skipped_reels', 0) + 1
                        process_post = False

                    # Taktik Agent copilot: one feed card per real (non-ad) post.
                    # The branches below set `feed_action` ('like'/'like_comment'/'skip')
                    # and `feed_reason`; the author is best-effort (None if not found).
                    post_author = self._get_current_post_author() if process_post else None
                    feed_action = None
                    feed_reason = None

                    # A post of the account the run acts as: no like under its own name, no
                    # visit of its own profile. Counted with the posts a filter left out.
                    if process_post and self._is_own_account(post_author):
                        self.logger.info(f"⏭️ Skipping own post (@{post_author})")
                        stats['posts_skipped_filter'] = stats.get('posts_skipped_filter', 0) + 1
                        process_post = False
                        feed_action, feed_reason = 'skip', 'own_account'

                    # Filter by like count when configured
                    if process_post and (min_likes > 0 or max_likes > 0):
                        post_metadata = self._extract_post_metadata()
                        self.logger.debug(f"🔍 Post metadata result: {post_metadata}")

                        if post_metadata:
                            post_likes = post_metadata.get('likes_count', 0) or 0
                            if min_likes > 0 and post_likes < min_likes:
                                self.logger.info(f"⏭️ Skipping post: {post_likes} likes < {min_likes} min")
                                stats['posts_skipped_filter'] = stats.get('posts_skipped_filter', 0) + 1
                                process_post = False
                                feed_action, feed_reason = 'skip', f"{post_likes} likes < min {min_likes}"
                            elif max_likes > 0 and post_likes > max_likes:
                                self.logger.info(f"⏭️ Skipping post: {post_likes} likes > {max_likes} max")
                                stats['posts_skipped_filter'] = stats.get('posts_skipped_filter', 0) + 1
                                process_post = False
                                feed_action, feed_reason = 'skip', f"{post_likes} likes > max {max_likes}"
                            else:
                                self.logger.info(f"✅ Post matches filter: {post_likes} likes (max: {max_likes})")
                        else:
                            self.logger.debug("⚠️ Could not extract post metadata, skipping filter")

                    if process_post:
                        # RELATIONSHIP filters are NOT applicable here, by design. This workflow
                        # engages OUR OWN feed — posts and story tray — which is our already
                        # subscribed audience. It visits no profile, reads no action button and
                        # follows nobody, so there is no
                        # de decision d'ACQUISITION a gater (contrairement a target/hashtag/likers).
                        # Every gesture on the post is filed under its author: the like
                        # through `record_as`, the comment through `username`. Without an
                        # author there is no ledger row, no deduplication and no cap, so the
                        # post is left alone rather than engaged off the record (the rule of
                        # the hashtag posts pass).
                        liked = False
                        commented = False
                        like_planned = comment_planned = False
                        judged = None
                        if not post_author:
                            self.logger.warning("Post author unreadable: post not engaged, it could not be recorded")
                        elif self._like_budget_spent():
                            self.logger.info("Like budget spent: post read, not liked")
                        else:
                            # The draws say what is planned on this post; the first lock judges it before
                            # any of it (`post_needs_decision`), and a post it did not keep, or could not
                            # judge, gets no gesture: never a like nor a comment on a post no model saw.
                            like_planned = random.randint(1, 100) <= effective_config.get('like_percentage', 100)
                            comment_planned = like_planned and random.randint(1, 100) <= effective_config.get('comment_percentage', 0)
                            if post_needs_decision(comment_planned=comment_planned, like_planned=like_planned, in_feed=True):
                                judged = self._judge_feed_post(post_author)
                                self._count_judgement(post_author, judged, stats)
                            if judged is not None and judged.skip_stage is None:
                                if self._like_current_post(record_as=post_author, post_checked=judged.bound_verdict):
                                    posts_liked += 1
                                    stats['likes_made'] += 1
                                    self.stats_manager.increment('likes')
                                    self.logger.info(f"❤️ Post liked ({posts_liked}/{effective_config['max_interactions']})")
                                    liked = True
                                else:
                                    self.logger.debug("Failed to like post")

                        # Instagram's "Try again later" right after the like, before the comment
                        # touches the screen: the first refusal ends the run.
                        blocked = liked and self._stop_if_action_blocked(post_author, 'like')

                        # Comment the post when planned: the production comment, filed at the send
                        # (`_comment_feed_post`), written on the judgement made before the like.
                        # Without an AI comment or a custom comment there is no comment at all, never
                        # a built-in template.
                        if liked and not blocked and comment_planned:
                            result = self._comment_feed_post(post_author, effective_config, prepared_comment=judged)
                            if result.get('commented'):
                                stats['comments_made'] += 1
                                self.stats_manager.increment('comments')
                                self.logger.info(f"💬 Comment posted (@{post_author})")
                                commented = True
                            # Nothing was sent when the comment was skipped: no screen to read.
                            if not result.get('skipped'):
                                blocked = self._stop_if_action_blocked(post_author, 'comment')

                        if liked or commented:
                            # An engaged feed post IS the output of this workflow (its quota counts
                            # posts), and its author an account interacted with, once.
                            stats['posts_engaged'] = stats.get('posts_engaged', 0) + 1
                            self.stats_manager.increment('posts_engaged')
                            # A post is engaged only once its author was read (no author, no ledger
                            # row, no like): the check says it to the type checker as well.
                            if post_author:
                                self._count_interacted_account(post_author, stats)

                        # A post planned for a gesture that the first lock did not keep (or that no
                        # judge saw) is left as it came: no reading of it, no visit of its author or of
                        # its likers. The next post.
                        left_alone = like_planned and (judged is None or judged.skip_stage is not None)

                        if liked:
                            feed_action = 'like_comment' if commented else 'like'
                            feed_reason = 'Commenté' if commented else 'Liké'
                        elif not post_author:
                            feed_action, feed_reason = 'skip', 'Auteur illisible'
                        elif left_alone:
                            feed_action, feed_reason = 'skip', "Refusé par l'IA" if judged is not None else 'Sans juge IA'
                        else:
                            feed_action, feed_reason = 'skip', 'Non liké (probabilité)'

                        # A block, or a stop asked during the like or the comment: no reading pause
                        # (it browses a carousel), no excursion.
                        if blocked or self._leaves_on_stop():
                            # The copilot card of this post first: it was liked.
                            IPCEmitter.emit_feed_decision(post_author, feed_action, reason=feed_reason)
                            break

                        if not left_alone:
                            # Human reading of the post (carousel, caption, content-aware dwell)
                            # replaces the fixed sleep: time is actually spent in front of the post.
                            self.scroll_actions.human_reading_pause(
                                read_captions=read_captions, browse_carousels=browse_carousels
                            )

                            # ACQUISITION from the feed (opt-in). This workflow long engaged only
                            # its own posts; these two modes take it out of the feed to go and
                            # find profiles. They are therefore off by default, and the RELATIONSHIP
                            # filters become relevant again as soon as they are active — unlike the
                            # feed-liking mode, there is a
                            # vraie decision d'acquisition a gater.
                            if visit_author and post_author:
                                self._engage_post_author(post_author, effective_config, stats)

                            if visit_likers:
                                self._engage_post_likers(effective_config, stats)

                    # Copilot feed card (skip pure ad-skips, which leave feed_action None).
                    if feed_action is not None:
                        IPCEmitter.emit_feed_decision(post_author, feed_action, reason=feed_reason)

                    # A stop during this post (its like, the author's profile, its likers): no
                    # suggestions pass and no swipe, the screen stays where the stop found it.
                    if self._leaves_on_stop():
                        break

                    # The suggestions carousel reached the screen: leave to follow
                    # en masse, puis on revient poursuivre le feed la ou on en etait.
                    if suggestion_passes_left > 0 and self.has_feed_suggestions_carousel():
                        suggestion_passes_left -= 1
                        pass_result = self.run_feed_suggestions_pass(effective_config)
                        stats['suggestion_follows'] = (
                            stats.get('suggestion_follows', 0) + pass_result.get('follows', 0)
                        )
                        stats['follows_made'] = (
                            stats.get('follows_made', 0) + pass_result.get('follows', 0)
                        )
                        self.logger.info(
                            f"Suggestions pass: {pass_result.get('follows', 0)} follow(s), "
                            f"stop={pass_result.get('stop_reason')}, "
                            f"contacts={pass_result.get('contacts_dialog')}"
                        )
                        if pass_result.get('entered') and not pass_result.get('returned_to_feed'):
                            self.logger.info("Could not get back to the feed - stopping")
                            break

                    # Human advance to the next REAL post (skips ads and suggestions,
                    # stops on metadata, reframes). One single advance point for the loop.
                    # While a suggestions pass is still owed, the crawl must NOT skip
                    # suggestion blocks: the netego carousel IS the block we are waiting
                    # for, and `scroll_feed_to_next_post` is the advance to the next REAL
                    # post — it scrolled straight past the carousel, so the probe above
                    # never saw it and the pass never fired (QA 2026-07-27: the dump showed
                    # the carousel on screen while the run kept liking posts).
                    res = self._advance_to_next_post(
                        skip_ads, skip_suggested and suggestion_passes_left <= 0,
                        on_ad=on_ad,
                    )
                    stats['posts_skipped_ads'] += res.get('ads_skipped', 0)
                    stats['posts_skipped_suggested'] = (
                        stats.get('posts_skipped_suggested', 0) + res.get('suggested_skipped', 0)
                    )

                    if not res.get('on_feed', False):
                        self.logger.info("🏁 Left the feed (reel/profile) - stopping")
                        break

                    # Followed feed exhausted: N filler gestures in a row, ads and suggestions only.
                    if res.get('filler_run'):
                        filler_streak += 1
                        if filler_streak >= self._TAIL_FILLER_RUNS:
                            self.logger.info("🏁 Feed tail (only recommendations) - stopping")
                            break
                    else:
                        filler_streak = 0

                # Two counts, never one for the other: the posts liked in the feed, and the
                # accounts interacted with (the authors of the posts engaged or visited, once each,
                # and the likers walked). The first used to be written over the second at the end
                # of the loop, and a run that visited authors reported its likes as its profiles.
                stats['posts_liked'] = posts_liked
                # The Feed's budget is counted in posts, which the session's limits do not know:
                # spent, it ends the run (`posts_cap`), or the run's loop relaunched the step until
                # its duration cap (Pixel 3, 2026-09-28: 2 posts browsed, then 5 more passes).
                if posts_checked >= effective_config['max_posts_to_check']:
                    stats['stop_reason'] = stop_reasons.posts_cap(posts_checked, effective_config['max_posts_to_check'])
                elif posts_liked >= effective_config['max_interactions']:
                    stats['stop_reason'] = stop_reasons.posts_cap(posts_liked, effective_config['max_interactions'])
                stats['success'] = True
                self.logger.info(
                    f"✅ Feed workflow completed: {posts_liked} posts liked, "
                    f"{stats.get('users_interacted', 0)} account(s) interacted with"
                )
                self.logger.info(
                    f"Feed posts judged by the AI: {stats.get('posts_judged', 0)}, "
                    f"kept {stats.get('posts_kept', 0)}, refused {stats.get('posts_refused', 0)}"
                    + (f" ({', '.join(f'{stage}: {n}' for stage, n in sorted(stats['refusals'].items()))})"
                       if stats.get('refusals') else "")
                    + (f", {stats['posts_unjudged']} left without a judge" if stats.get('posts_unjudged') else "")
                )
                return stats
            
            stats['success'] = True
            self.logger.info(f"✅ Feed workflow completed: {stats['users_interacted']} interactions")
            
        except Exception as e:
            self.logger.error(f"Error in feed workflow: {e}")
            stats['errors'] += 1
        
        return stats
