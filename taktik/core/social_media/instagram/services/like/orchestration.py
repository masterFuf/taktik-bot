"""Like orchestration — like_profile_posts, sequential scroll, like_current_post."""

import time
from enum import Enum
from typing import Callable, Dict, List, Any, Optional
from loguru import logger

from taktik.core.ai.comments.double_lock import post_needs_decision
from taktik.core.contract.shared import PROFILE_LEFT_ADULT_CONTENT
from taktik.core.social_media.instagram.actions.base.base_business import BaseBusinessAction
from taktik.core.social_media.instagram.actions.base.base_business.term_exclusion import (
    PostVerdict,
    check_post_terms,
    still_the_post_checked,
)
from taktik.core.social_media.instagram.services.comment.prepared import PreparedComment
from taktik.core.social_media.instagram.services.profile import ProfileBusiness
from taktik.core.social_media.instagram.services.like.post_navigation import PostNavigationMixin
from taktik.core.shared.behavior.like_method import should_double_tap_like, should_like_this_post
from taktik.core.shared.diagnostics import like_confirmation, run_halt
from taktik.core.shared.diagnostics.screen_snapshot import capture_screen_snapshot
from taktik.core.shared.behavior.engagement_sequence import plan_engagement_sequence
from taktik.core.social_media.instagram.ui.selectors.shell.navigation import NAVIGATION_SELECTORS
from taktik.core.social_media.instagram.ui.selectors.support.debug import DEBUG_SELECTORS
from taktik.core.social_media.instagram.ui.selectors.surfaces.post import POST_SELECTORS
from taktik.core.social_media.instagram.ui.selectors.surfaces.profile import PROFILE_SELECTORS
from taktik.core.social_media.instagram.ui.extractors import post_signature

# Share of the framed post's media a like's double tap aims in: its middle, as the image band of
# the screen did, but of the post's own media.
_DOUBLE_TAP_BAND_X = (0.30, 0.70)
_DOUBLE_TAP_BAND_Y = (0.25, 0.75)

# Pauses before each new reading of a heart that does not say liked yet after a like gesture. A slow
# phone playing a video shows its heart turned later than the first reading: on a Pixel 3a, 11 likes
# of one run were read as not given, every one on a video, and the posts said liked afterwards.
_HEART_RECHECK_PAUSES_S = (0.5, 0.8)


class FramedLike(Enum):
    """What a like of the post on screen did (`LikeOrchestration.like_current_post`, and
    `like_framed_post` on a list). A like is counted on LIKED only: an already-liked post is no
    like given."""

    LIKED = "liked"                  # the heart of its own row turned after our gesture
    ALREADY_LIKED = "already_liked"  # that heart was on already: no gesture
    NOT_LIKED = "not_liked"          # no gesture, or one whose effect that heart did not show
    EXCLUDED = "excluded"            # left out for the account's excluded terms: no gesture, said


class LikeOrchestration(PostNavigationMixin, BaseBusinessAction):

    #: Reads and judges the framed post for a comment by AI, before any gesture on it: set by the AI hooks
    #: (`install_instagram_ai_hooks`) when the AI writes the comments, called with the walk and the
    #: profile's handle; never raises. None without them: the walk likes and comments as it does without AI.
    judge_post_before_comment: Optional[Callable[[Any, str], PreparedComment]] = None

    def __init__(self, device, session_manager=None, automation=None):
        super().__init__(device, session_manager, automation, "like")
        # The bridge monkeypatch (bridges/instagram/common/ipc_stats.py) wires the IPC
        # callback onto EVERY BaseStatsManager at __init__ — including this class's own
        # (module "like"). A single increment here would publish a near-empty snapshot
        # over the workflow's counters in the UI, so cut the callback: live counters flow
        # exclusively through the injected on_like/on_comment callbacks. This turns the
        # "never increment from this class" rule from discipline into a guarantee.
        self.stats_manager.set_on_stats_callback(None)
        self.profile_selectors = PROFILE_SELECTORS
        self.navigation_selectors = NAVIGATION_SELECTORS
        self.debug_selectors = DEBUG_SELECTORS
        self.post_selectors = POST_SELECTORS
        
        from taktik.core.social_media.instagram.ui.detectors.problematic_page import ProblematicPageDetector
        self.problematic_page_detector = ProblematicPageDetector(device, debug_mode=False)
        
        self.profile_business = ProfileBusiness(device, session_manager)
        
        self.default_config = {
            'like_delay_range': (2, 5),
            'navigation_delay_range': (1, 3),
            'skip_already_liked': True
        }
    
    @staticmethod
    def _notify_gesture(callback: Optional[Callable[[], None]], label: str) -> None:
        """Fire a live-counter callback without ever letting it break the run."""
        if callback is None:
            return
        try:
            callback()
        except Exception as e:
            logger.debug(f"Live {label} counter callback failed: {e}")

    def like_profile_posts(self, username: str, max_likes: int = 3,
                          navigate_to_profile: bool = True,
                          config: dict = None,
                          profile_data: dict = None,
                          should_comment: bool = False,
                          custom_comments: list = None,
                          max_comments: int = 1,
                          should_like: bool = True,
                          on_like: Optional[Callable[[], None]] = None,
                          on_comment: Optional[Callable[[], None]] = None) -> dict:
        """Like (and optionally comment) a profile's posts.

        on_like / on_comment: optional callbacks fired the INSTANT a like/comment lands,
        so the caller can move its live counters gesture by gesture. This class owns its
        own BaseStatsManager (module "like"), which is NOT the workflow's — incrementing
        it here would publish a second, empty counter set over the workflow's own. The
        caller injects what it wants counted; nothing here reaches for IPC.
        """
        config = {**self.default_config, **(config or {})}
        
        stats = {
            'username': username,
            'posts_liked': 0,
            'posts_commented': 0,
            'posts_skipped': 0,
            'errors': 0,
            'success': False
        }
        
        try:
            self.logger.info(
                f"Starting post interactions for @{username} "
                f"(likes: {max_likes if should_like else 0}, "
                f"comments: {max_comments if should_comment else 0})"
            )
            
            if navigate_to_profile:
                if not self.nav_actions.navigate_to_profile(username):
                    self.logger.error(f"Failed to navigate to @{username}")
                    stats['errors'] += 1
                    return stats
            
            if profile_data:
                profile_info = profile_data
            else:
                profile_info = self.profile_business.get_complete_profile_info(username=username, navigate_if_needed=False)
            
            if not profile_info:
                self.logger.error(f"Failed to get profile info for @{username}")
                stats['errors'] += 1
                return stats
            
            if profile_info.get('is_private', False):
                self.logger.warning(f"@{username} is a private account")
                stats['errors'] += 1
                return stats
            
            sequential_stats = self.like_posts_with_sequential_scroll(
                username, max_likes, config, profile_data=profile_info,
                should_comment=should_comment, custom_comments=custom_comments,
                max_comments=max_comments,
                should_like=should_like, on_like=on_like, on_comment=on_comment
            )
            posts_liked = sequential_stats['posts_liked']
            posts_commented = sequential_stats.get('posts_commented', 0)
            stats['posts_liked'] = posts_liked
            stats['posts_commented'] = posts_commented
            stats['posts_seen'] = sequential_stats.get('posts_seen', 0)
            stats['method'] = sequential_stats.get('method', 'sequential_scroll')
            for shortfall_count in ('passed_by_draw', 'likes_refused', 'already_liked', 'posts_excluded',
                                    'unique_posts_seen'):
                stats[shortfall_count] = sequential_stats.get(shortfall_count, 0)
            if sequential_stats.get('left_profile'):
                stats['left_profile'] = sequential_stats['left_profile']
            if sequential_stats.get('technical_failure'):
                stats['technical_failure'] = True
                stats['failure_stage'] = sequential_stats.get('failure_stage')
            
            # Legacy grid method removed - sequential scroll is now the only method
            
            self.logger.debug(f"Checking session_manager: hasattr={hasattr(self, 'session_manager')}, session_manager={self.session_manager}, posts_liked={posts_liked}")
            if hasattr(self, 'session_manager') and self.session_manager and posts_liked > 0:
                try:
                    for i in range(posts_liked):
                        self.session_manager.record_action('like_posts', success=True, source=username)
                    self.logger.debug(f"Session stats recorded: {posts_liked} individual likes for @{username}")
                except Exception as e:
                    self.logger.error(f"Unable to record likes in session counters")
                    
                    stats['posts_liked'] = 0
                    stats['success'] = False
                    
                    raise Exception(f"Likes cancelled for @{username} - session counter recording failed: {e}")
            else:
                self.logger.warning(f"Stats NOT recorded - Reason: session_manager={self.session_manager}, posts_liked={posts_liked}")
            
            if posts_liked > 0:
                # Batched DB write at end of profile — pass the real per-like times
                # captured during the scroll so the rows don't all share this second.
                self._record_action(username, 'LIKE', posts_liked,
                                    timestamps=sequential_stats.get('like_times'))
            
            stats['success'] = (
                stats['posts_liked'] > 0 or stats['posts_commented'] > 0
            )
            self.logger.info(
                f"Post interactions completed for @{username}: "
                f"{stats['posts_liked']} liked, {stats['posts_commented']} commented"
            )
            
            return stats
            
        except Exception as e:
            self.logger.error(f"General error liking @{username}: {e}")
            stats['errors'] += 1
            return stats

    def like_posts_with_sequential_scroll(self, username: str, max_likes: int = 3, config: dict = None, profile_data: dict = None,
                                         should_comment: bool = False, custom_comments: list = None,
                                         max_comments: int = 1,
                                         should_like: bool = True,
                                         on_like: Optional[Callable[[], None]] = None,
                                         on_comment: Optional[Callable[[], None]] = None) -> dict:
        """Like posts with sequential scroll method.

        Args:
            should_like: If False, skip liking posts (only comment if should_comment is True)
            on_like/on_comment: fired as each gesture lands (see like_profile_posts).
        """
        config = {**self.default_config, **(config or {})}
        
        stats = {
            'username': username,
            'posts_liked': 0,
            'posts_commented': 0,
            'posts_seen': 0,
            'success': False,
            'errors': 0,
            'method': 'sequential_scroll',
            # Real time of each successful like, captured as it happens. The DB write is
            # batched at the end of the profile (like_profile_posts), so without these
            # every like of the batch would share one insert-time second.
            'like_times': [],
            # Why a walk can give fewer likes than its plan, said by `why_like_fell_short`:
            # posts the draw passed, likes the screen did not take, posts liked already.
            'passed_by_draw': 0,
            'likes_refused': 0,
            'already_liked': 0,
            # Posts the account's excluded terms left out (`FramedLike.EXCLUDED`): neither liked nor
            # commented, said on the `term_exclusion` line.
            'posts_excluded': 0,
            # Set when the walk left the profile before any gesture on a post (`PROFILE_LEFT_ADULT_CONTENT`).
            'left_profile': None,
        }
        
        try:
            self.logger.info(f"Sequential scroll method for @{username}")
            
            if profile_data:
                profile_info = profile_data
            else:
                profile_info = self.profile_business.get_complete_profile_info(username=username, navigate_if_needed=False)
            # 0 here means « no count to plan on »: a posts count not read (None) plans like none.
            total_posts_on_profile = (profile_info.get('posts_count') if profile_info else None) or 0
            
            like_goal = max_likes if should_like else 0
            comment_goal = max_comments if should_comment else 0
            inspection_budget = max(like_goal * 5, comment_goal * 3, 1)
            if total_posts_on_profile > 0:
                max_posts_to_see = min(total_posts_on_profile, inspection_budget)
                self.logger.info(f"Profile has {total_posts_on_profile} posts - viewing max {max_posts_to_see}")
            else:
                max_posts_to_see = inspection_budget
                self.logger.debug(f"Post count unknown - max {max_posts_to_see} by default")
            
            posts_liked = 0
            posts_commented = 0
            comment_attempts = 0
            posts_seen = 0
            
            if not self._open_entry_post_of_profile(
                total_posts_on_profile,
                username=username,
                posts_to_inspect=max_posts_to_see,
            ):
                self.logger.error("Failed to open entry post of profile")
                stats['errors'] += 1
                stats['technical_failure'] = True
                stats['failure_stage'] = 'post_entry'
                return stats

            self.logger.success("Entry post opened, starting sequential scroll")
            like_confirmation.posts_entered()

            consecutive_identical_posts = 0
            seen_posts_signatures = set()
            unique_posts_seen = 0
            
            def objectives_pending():
                return (
                    (should_like and posts_liked < max_likes)
                    or (should_comment and posts_commented < max_comments)
                )

            while objectives_pending() and posts_seen < max_posts_to_see:
                posts_seen += 1
                stats['posts_seen'] = posts_seen
                
                time.sleep(0.3)

                is_reel = False  # default so the reel-aware navigation below is safe even if extraction throws
                try:
                    is_reel = self._is_current_post_reel()
                    current_likes = self._extract_likes_count_from_ui(is_reel=is_reel)
                    current_comments = self._extract_comments_count_from_ui(is_reel=is_reel)
                    
                    signature = self._visit_signature(current_likes, current_comments, is_reel)

                    self.logger.debug(f"Extracted signature: {signature} | Already seen: {len(seen_posts_signatures)} posts")

                    is_new_post = signature not in seen_posts_signatures

                    if is_new_post:
                        seen_posts_signatures.add(signature)
                        unique_posts_seen += 1
                        consecutive_identical_posts = 0
                        
                        post_type = "Reel" if is_reel else "Post"
                        self.logger.info(f"{post_type} #{unique_posts_seen} UNIQUE (scroll #{posts_seen}) - {current_likes} likes, {current_comments} comments - Likes: {posts_liked}/{max_likes}")
                    else:
                        # A post met again is passed at once: no glance, no reading.
                        consecutive_identical_posts += 1
                        self.logger.debug(f"Already seen post (signature: {signature}) - scroll #{consecutive_identical_posts}/6")
                        
                        if consecutive_identical_posts >= 6:
                            self.logger.warning(f"End of feed detected after {unique_posts_seen} unique posts - stopping scroll")
                            break
                        
                        if posts_seen < max_posts_to_see:
                            if not self._advance_or_exit_reel(is_reel, total_posts_on_profile, username):
                                break
                        continue
                    
                except Exception as e:
                    self.logger.debug(f"Error extracting post metadata #{posts_seen}: {e}")
                    self.logger.info(f"Post #{posts_seen}/{max_posts_to_see} - Metadata unavailable - Likes: {posts_liked}/{max_likes}")
                    consecutive_identical_posts = 0
                
                if not objectives_pending():
                    self.logger.success("Post interaction objectives reached - stopping scroll")
                    break

                # A human glances at each post the first time they reach it, whatever brought it
                # on screen (grid entry, vertical advance, reopen after a Reel). The deliberate
                # description read is an engagement step (engagement_sequence). When the AI writes the
                # comment planned on this post, it judges the post during that glance, before any gesture.
                comment_planned = should_comment and posts_commented < max_comments and comment_attempts < 3
                prepared = None
                judge = self.judge_post_before_comment
                if judge is not None and post_needs_decision(comment_planned=comment_planned):
                    prepared = self._judge_while_glancing(judge, username)
                    comment_attempts += 1
                    if prepared.leave_profile:
                        self.logger.warning(
                            f"🔞 @{username}: a post of sexual content — no like, no comment, leaving the profile")
                        stats['left_profile'] = PROFILE_LEFT_ADULT_CONTENT
                        break
                else:
                    self._glance_at_post()

                # The plan decided how many likes; the draw only chooses which posts get them, and
                # gives way once the likes owed reach the posts left to see (`should_like_this_post`).
                if should_like:
                    likes_owed = max_likes - posts_liked
                    posts_left = max_posts_to_see - posts_seen + 1
                    like_this_post = should_like_this_post(
                        likes_owed=likes_owed, posts_left=posts_left, position=unique_posts_seen,
                    )
                    self.logger.debug(
                        f"Post #{posts_seen}: {likes_owed} like(s) owed, {posts_left} post(s) left, "
                        f"liked: {like_this_post}"
                    )
                    if not like_this_post and likes_owed > 0:
                        stats['passed_by_draw'] += 1
                else:
                    like_this_post = False

                do_like_this = like_this_post and posts_liked < max_likes
                # A comment the AI declined on this post is said already (`comment_skip`): the like stays.
                do_comment_this = comment_planned and (prepared is None or prepared.skip_stage is None)

                # The account's excluded terms, read once for this post: its like acts on this
                # verdict (`like_current_post`), without a second reading of the caption. The AI's
                # judgement made it on its own reading already.
                post_checked = None
                if do_like_this or do_comment_this:
                    if prepared is not None and prepared.post_checked is not None:
                        post_checked = prepared.post_checked
                    else:
                        post_checked = check_post_terms(self, author_hint=username)
                    if not post_checked.allowed:
                        # Left out (said on the `term_exclusion` line): neither liked nor commented,
                        # and no like the screen refused.
                        stats['posts_excluded'] += 1
                        do_like_this = do_comment_this = False

                if do_like_this or do_comment_this:
                    already_liked = self._is_post_already_liked() if do_like_this else False
                    if already_liked is None:
                        self.logger.debug(f"Post #{posts_seen}: whether it is liked is unknown - not liked")
                        do_like_this = False
                    elif already_liked:
                        self.logger.debug(f"Post #{posts_seen} already liked - skipping to avoid unlike")
                        stats['already_liked'] += 1
                        do_like_this = False
                    if do_like_this or do_comment_this:
                        if do_comment_this and prepared is None:
                            comment_attempts += 1
                        # Vary the choreography: like / read description / comment in a
                        # human, non-fixed order (A: like→read→comment, B: read→like→comment,
                        # C: like+comment no read, D: read→like, …). See engagement_sequence.
                        sequence = plan_engagement_sequence(do_like_this, do_comment_this)
                        self.logger.debug(f"Post #{posts_seen}: engagement pattern {sequence}")
                        liked_ok, commented_ok = self._run_engagement_sequence(
                            sequence, username, custom_comments, config, post_checked=post_checked,
                            prepared_comment=prepared,
                        )
                        if do_like_this and not liked_ok:
                            stats['likes_refused'] += 1
                        if liked_ok:
                            posts_liked += 1
                            stats['posts_liked'] = posts_liked
                            stats['like_times'].append(self._action_timestamp())
                            self.logger.success(f"Post #{posts_seen} liked ({posts_liked}/{max_likes})")
                            self._notify_gesture(on_like, 'like')
                        if commented_ok:
                            posts_commented += 1
                            stats['posts_commented'] = posts_commented
                            self._notify_gesture(on_comment, 'comment')
                        if run_halt.arret_demande():
                            # A refusal seen after a gesture of this post: no next post.
                            self.logger.warning("⛔ Run stop requested — leaving the posts")
                            break
                        if like_confirmation.leave_posts_asked():
                            # The likes of these posts do not show: no next one here, the run goes on.
                            self.logger.warning(
                                f"{like_confirmation.UNCONFIRMED_LIKES_BEFORE_LEAVING} likes in a row not "
                                "confirmed by the screen — leaving these posts, the run goes on")
                            break
                else:
                    self.logger.debug(f"Post #{posts_seen} not engaged")

                # Stop on the post that fulfilled the requested objective. Waiting for
                # the next loop condition used to perform one extra navigation first,
                # opening a post the bot had no intention (or budget) to inspect.
                if not objectives_pending():
                    self.logger.success(
                        "Post interaction objectives reached - "
                        "stopping before next post"
                    )
                    break

                if posts_seen < max_posts_to_see:
                    # One owner for the transition rule: normal posts advance sequentially;
                    # freshly opened Reels exit through the grid so we never enter the global
                    # Reels feed. The latter path requires an unseen profile-grid cell.
                    if not self._advance_or_exit_reel(
                        is_reel, total_posts_on_profile, username
                    ):
                        if is_reel:
                            self.logger.debug("Reel exit to grid failed — stopping to avoid getting trapped in the reels feed")
                        else:
                            self.logger.warning("Unable to navigate to next post - end of scroll")
                        break

                self._human_like_delay('scroll')
            
            self._return_to_profile_from_post()
            
            stats['success'] = posts_liked > 0 or posts_commented > 0
            stats['unique_posts_seen'] = unique_posts_seen
            self.logger.success(f"[FINAL] Sequential scroll completed: {posts_liked}/{max_likes} posts liked from {unique_posts_seen} unique posts ({posts_seen} scrolls)")
            return stats
            
        except Exception as e:
            self.logger.error(f"Error in like_posts_with_sequential_scroll: {e}")
            stats['errors'] += 1
            try:
                self._return_to_profile_from_post()
            except Exception:
                pass
            return stats

    def like_current_post(self, record_as: Optional[str] = None,
                          post_checked: Optional[PostVerdict] = None) -> FramedLike:
        """Like the post on screen, and say what the like did: LIKED (liked now), ALREADY_LIKED
        (its heart was on already: no gesture) or NOT_LIKED. A caller counts a like on LIKED
        only: an already-liked post is no like given.

        `record_as` is the post author, given by a caller that keeps no ledger of its own for
        this like (the hashtag posts pass): the like is then written to the action ledger and
        the session counter at the moment of the gesture. The profile sequence leaves it None,
        because it records its likes in one batch at the end of the profile. An already-liked
        post is never recorded. On a list, the framed post only.

        The account's excluded terms first (`term_exclusion.check_post_terms`): a post they leave
        out is EXCLUDED, said on the `term_exclusion` line, and nothing is tapped. `post_checked` is
        the verdict a caller already made on this post (the walk of a profile's posts): the caption
        is not read again, and on a list the like still goes to the post it was made on only.
        """
        try:
            verdict = post_checked if post_checked is not None else check_post_terms(self, author_hint=record_as)
            if not verdict.allowed:
                return FramedLike.EXCLUDED
            # A list of posts first: its readers need no like button on screen, and the framed
            # post's may be under the bottom (`_like_framed_post` brings it up), when the post
            # screen's signals are like buttons and would call the list "not a post screen".
            target = self._framed_like_target()
            if target is None:
                self.logger.warning("Screen unreadable: no like")
                return FramedLike.NOT_LIKED
            if target["list"]:
                if not still_the_post_checked(self, verdict, target.get("identity"), "like"):
                    return FramedLike.NOT_LIKED
                return self._like_framed_post(target, record_as)

            if not self.detection_actions.is_on_post_screen():
                self.logger.warning("Not on a post screen")
                return FramedLike.NOT_LIKED

            # Its heart is read before it is tapped: a tap on the heart of a liked post takes the
            # like back, so a heart that cannot be read is not tapped.
            liked = self.detection_actions.is_post_liked()
            if liked is None:
                self.logger.warning("Whether the post is liked is unknown: no like")
                return FramedLike.NOT_LIKED
            if liked:
                self.logger.debug("Post already liked")
                return FramedLike.ALREADY_LIKED

            # Alternate like methods like a human (telemetry showed the profile-posts
            # path always used the button): ~45% an image double-tap, else the button.
            # Off a list, the single post is the Reels/clips player's: one gesture, then its heart
            # says what it did (`liked_button_indicators` covers the reel like_button).
            if should_double_tap_like():
                return self._like_outcome(self._double_tap_like_image(), "image double-tap", record_as)

            if not self.click_actions.like_post():
                self.logger.warning("Failed to like: no heart to tap")
                return FramedLike.NOT_LIKED
            self._human_like_delay('click')
            return self._like_outcome(
                self._heart_after_gesture(self.detection_actions.is_post_liked), "button", record_as)

        except Exception as e:
            self.logger.error(f"Error liking current post: {e}")
            return FramedLike.NOT_LIKED

    def _framed_like_target(self) -> Optional[Dict[str, Any]]:
        """Where a like of the framed post goes (`PostReadingMixin.framed_post_like_target`); a
        host without that reader (a bare test host) likes as off a list."""
        reader = self._framed_post_reader("framed_post_like_target")
        if reader is None:
            return {"list": False}
        target = reader()
        return target if isinstance(target, dict) else None

    def like_framed_post(self, record_as: Optional[str] = None,
                         post_checked: Optional[PostVerdict] = None) -> FramedLike:
        """Like the framed post of a list of posts (the home feed, a profile's posts, a hashtag's):
        the like `like_current_post` gives on a list, which says apart a post liked now from a post
        already liked. The Feed likes through it: an already-liked post is no like of its run.

        `record_as` (the post author) files the like once its heart is seen turned. Nothing is
        liked off a list: the full-screen Reel viewer is `like_current_post`'s. A post the account's
        excluded terms leave out is EXCLUDED, as in `like_current_post`. `post_checked` is the verdict
        a caller already made on this post (the Feed's, from the first lock's reading): the caption is
        not read again, and the like goes to the post it was made on only."""
        verdict = post_checked if post_checked is not None else check_post_terms(self, author_hint=record_as)
        if not verdict.allowed:
            return FramedLike.EXCLUDED
        target = self._framed_like_target()
        if target is None:
            self.logger.warning("Screen unreadable: no like")
            return FramedLike.NOT_LIKED
        if not target["list"]:
            self.logger.warning("Not a list of posts: no like")
            return FramedLike.NOT_LIKED
        if not still_the_post_checked(self, verdict, target.get("identity"), "like"):
            return FramedLike.NOT_LIKED
        return self._like_framed_post(target, record_as)

    def _like_framed_post(self, target: Dict[str, Any], record_as: Optional[str]) -> FramedLike:
        """Like the framed post of a list, and nothing else: a double tap on its media or a tap on
        the heart of its own row, the gesture a human alternates (`should_double_tap_like`). A
        video is liked by its heart only: once it has played a few seconds, a double tap on it
        opens the full-screen viewer instead of liking, far more often than the heart misses. The
        heart is what says whether the like took, so it must be on screen: when the row runs under
        the bottom, a short drag brings it up first (`_show_framed_post_heart`), and no like when
        it cannot, or when the post is no longer the same. One gesture per like: what its heart then
        says is the answer (`_like_outcome`)."""
        identity = target.get("identity")
        if target.get("heart") is None:
            shown = self._show_framed_post_heart(identity)
            if shown is None:
                return FramedLike.NOT_LIKED
            target = shown
        if target.get("liked"):
            self.logger.debug("Post already liked")
            return FramedLike.ALREADY_LIKED

        on_image = target.get("media") is not None and not target.get("video")
        if on_image and should_double_tap_like():
            self.device.human_double_tap(self._double_tap_region(target["media"]))
            how = "image double-tap"
        else:
            self.device.human_tap(target["heart"])
            how = "button"
        self._human_like_delay('click')
        seen = self._heart_after_gesture(
            lambda: self._framed_post_liked(self._framed_like_target(), identity))
        return self._like_outcome(seen, how, record_as)

    def _heart_after_gesture(self, read: Callable[[], Optional[bool]]) -> Optional[bool]:
        """What a heart says after a like gesture: `read` once, then again after each pause of
        `_HEART_RECHECK_PAUSES_S` while it does not say liked. It only reads: the heart is never
        tapped again (`_like_outcome`). The last reading is the answer."""
        seen = read()
        for reading, pause in enumerate(_HEART_RECHECK_PAUSES_S, start=2):
            if seen:
                break
            time.sleep(pause)
            seen = read()
            if seen:
                self.logger.debug(f"Heart seen liked on reading {reading}, after the gesture")
        return seen

    def _like_outcome(self, seen: Optional[bool], how: str, record_as: Optional[str]) -> FramedLike:
        """What a like gesture, once played, did: the one answer of every like, on a list or off it.

        `seen`: its heart says the post is liked (None: it could not be read). Not seen, the heart is
        NOT tapped to try again: a tap on a heart that does not say it is liked but is takes the like
        back, which cost 168 likes in one evening. The post stays as the gesture left it, not counted;
        the first ones of a run keep their screen, and after a few in a row `like_confirmation` asks
        to leave the posts, then stops the run."""
        if seen:
            self.logger.debug(f"Post liked ({how})")
            like_confirmation.like_seen()
            self.record_post_like(record_as)
            return FramedLike.LIKED
        self.logger.warning(
            f"Like not confirmed: after the {how}, its heart "
            f"{'could not be read' if seen is None else 'does not say liked'}. Not counted, "
            "and its heart is not tapped, which could take back a like the gesture gave"
        )
        self._keep_screen_of_like_not_seen()
        like_confirmation.like_not_seen()
        return FramedLike.NOT_LIKED

    def _keep_screen_of_like_not_seen(self) -> None:
        """The screen as the gesture and its readings left it, for the first likes not seen of a run
        (`like_confirmation.screen_to_keep`): its dump says what the heart reads, its picture what
        the heart shows. Kept before anything else moves the post; it never fails the like."""
        if like_confirmation.screen_to_keep():
            capture_screen_snapshot(self.device, "like_not_seen", session_id=self._get_session_id())

    def _show_framed_post_heart(self, identity: Optional[str]) -> Optional[Dict[str, Any]]:
        """The framed post's heart runs under the bottom of the list: bring its row up with the
        scroll owner's short drag (`PostReadingMixin.show_framed_post_buttons`), then the like
        target of the SAME post, its heart on screen. None, and why in the log, when there is no
        framed post, no such gesture on this host, no gesture that could show it, a post that
        changed during it, or a heart still off the screen. The checks are the scroll owner's
        (`show_framed_post_row_of`), the same for the opening of the post's likers."""
        show = self._framed_post_reader("show_framed_post_row_of")
        if show is None:
            self.logger.warning(f"Framed post's like button not on screen ({identity}): no like")
            return None
        shown = show(identity, "like")
        return shown if isinstance(shown, dict) else None

    def _framed_post_liked(self, target: Optional[Dict[str, Any]], identity: Optional[str]) -> Optional[bool]:
        """What the heart of the post `identity` says in `target`, a like target read after the
        gesture. None, and why in the log, when the heart read is not that post's: a heart that
        does not say liked and a heart that was not read are two answers (`_like_outcome`)."""
        if target is None:
            why = "the screen could not be read"
        elif not target.get("list"):
            why = "the screen is no longer a list of posts"
        elif target.get("identity") != identity:
            why = f"the framed post is now {target.get('identity')}"
        elif target.get("liked") is None:
            why = "its heart is no longer on screen"
        else:
            return bool(target["liked"])
        self.logger.debug(f"Heart of {identity} not read after the gesture: {why}")
        return None

    @staticmethod
    def _double_tap_region(media) -> tuple:
        """The middle of the framed post's media, away from its edges, where Instagram draws the
        tag, sound and slide-index badges."""
        left, top, right, bottom = media
        width, height = right - left, bottom - top
        return (
            left + int(width * _DOUBLE_TAP_BAND_X[0]), top + int(height * _DOUBLE_TAP_BAND_Y[0]),
            left + int(width * _DOUBLE_TAP_BAND_X[1]), top + int(height * _DOUBLE_TAP_BAND_Y[1]),
        )

    def record_post_like(self, username: Optional[str]) -> None:
        """Ledger row and session counter for ONE post like, written at the gesture. Never
        fails the like: the post is liked on Instagram whatever happens here.

        Public because it is THE way a post like is filed: `like_current_post(record_as=...)`
        and `like_framed_post(record_as=...)` (the Feed's like) call it once the framed post's
        heart is seen turned."""
        if not username:
            return
        if self.session_manager:
            try:
                self.session_manager.record_action('like_posts', success=True, source=username)
            except Exception as exc:
                self.logger.error(f"Failed to increment like session counter: {exc}")
        self._record_action(username, 'LIKE', 1)

    def _framed_post_reader(self, reader_name: str):
        """A reader of the framed post from its owner (`PostReadingMixin`, through
        `scroll_actions`); None when this host has no such reader (a bare test host)."""
        reader = getattr(getattr(self, "scroll_actions", None), reader_name, None)
        return reader if callable(reader) else None

    def _framed_post_reading(self, reader_name: str) -> Optional[str]:
        """Ask the reading owner about the framed post; None when this host has no such reader."""
        reader = self._framed_post_reader(reader_name)
        reading = reader() if reader is not None else None
        return reading if isinstance(reading, str) else None

    def _visit_signature(self, likes, comments, is_reel) -> str:
        """How the visit tells its posts apart: the framed post's own header and counters
        (`framed_post_signature`), read inside its window only. The counters triplet read on the
        whole screen (`post_signature`) only when no header is framed (full-screen Reel viewer):
        on a list it takes a neighbour's numbers, and small posts of one account share them."""
        framed = self._framed_post_reading("framed_post_signature")
        if framed:
            return f"framed:{framed}"
        return post_signature(likes, comments, is_reel)

    def _current_post_signature(self) -> str:
        """Which post the screen frames, to check that a description read did not move the frame
        onto ANOTHER post before we act: the description of the framed post's own header
        (`framed_post_identity`), which no neighbour, carousel slide or like can change. The
        counters triplet only when no header is framed (full-screen Reel viewer). Empty string
        when nothing can be read."""
        try:
            identity = self._framed_post_reading("framed_post_identity")
            if identity:
                return f"framed:{identity}"
            is_reel = self._is_current_post_reel()
            return post_signature(
                self._extract_likes_count_from_ui(is_reel=is_reel),
                self._extract_comments_count_from_ui(is_reel=is_reel),
                is_reel,
            )
        except Exception as exc:
            self.logger.debug(f"Post identity unreadable: {exc}")
            return ""

    def _judge_while_glancing(self, judge: Callable[[Any, str], PreparedComment], username: str) -> PreparedComment:
        """Judge the framed post during the glance at it: the wait before the first gesture is the
        longer of the two, never their sum. The glance is drawn as `_glance_at_post` draws it; the
        judgement (a reading of the post and one call, 2 s in the median of its bench) runs inside it,
        and only what is left of the glance is waited after."""
        glance_s = self._glance_seconds()
        started = time.monotonic()
        prepared = judge(self, username)
        rest = glance_s - (time.monotonic() - started)
        if rest > 0:
            time.sleep(rest)
        return prepared

    def _run_engagement_sequence(self, sequence, username, custom_comments, config,
                                 post_checked: Optional[PostVerdict] = None,
                                 prepared_comment: Optional[PreparedComment] = None) -> tuple:
        """Execute the ordered engagement steps (read / like / comment) for one post.

        A failed like aborts the rest. CRUCIALLY: reading a description can scroll the
        frame onto the NEXT post (the reframe is best-effort, see PostReadingMixin), so any
        like/comment that FOLLOWS a read is guarded by a post-identity signature check —
        without it, pattern E (read→comment→like) could post a comment on the wrong post.
        On drift we abort the post's sequence rather than act on the wrong post.

        A post the account's excluded terms leave out at its like gets no comment either.
        `post_checked` is the walk's verdict on this post, given to its like; `prepared_comment` the
        AI's judgement of it, given to its comment."""
        liked = commented = False
        sig_before_read = None   # set after a read → the next action must re-verify identity
        frame_lost = False       # the read moved the post and could not bring it back

        for step in sequence:
            if step == 'read':
                sig_before_read = self._current_post_signature()
                frame_lost = self._read_post_description() is False
            elif step in ('like', 'comment'):
                # If a read just happened, confirm we're still on the same post.
                if sig_before_read is not None:
                    if frame_lost or self._current_post_signature() != sig_before_read:
                        self.logger.warning("Frame drifted after reading the description — "
                                            "aborting this post's sequence (wrong post)")
                        break
                    sig_before_read = None   # confirmed once; our own like changes the count
                if step == 'like':
                    outcome = self.like_current_post(post_checked=post_checked)
                    if outcome is FramedLike.EXCLUDED:
                        break
                    # Only a like given now is counted: an already-liked post is no like of this
                    # profile, and its sequence goes on as before.
                    liked = outcome is FramedLike.LIKED
                    # "Try again later" right after the tap, before anything else touches the
                    # screen: a refused like can read as landed or as failed.
                    if self._stop_if_action_blocked(username, 'like'):
                        break
                    if outcome is FramedLike.NOT_LIKED:
                        self.logger.warning("Failed to like — aborting this post's sequence")
                        break
                else:  # comment
                    if self._comment_current_post(username, custom_comments, config, prepared_comment):
                        commented = True
                    if self._stop_if_action_blocked(username, 'comment'):
                        break
        return liked, commented

    def _read_post_description(self) -> bool:
        """Open + read the post's description like a human (carousel + caption expand +
        content-aware dwell), then reframe the post so the next action (like/comment)
        targets the right screen. Reuses the shared PostReadingMixin via scroll_actions.
        Returns False when the reading moved the post and the screen never showed it back."""
        try:
            self.scroll_actions.human_reading_pause()
        except Exception as e:
            self.logger.debug(f"read description skipped: {e}")
        return getattr(self.scroll_actions, "last_reading_reframed", None) is not False

    def _comment_current_post(self, username, custom_comments, config,
                              prepared_comment: Optional[PreparedComment] = None) -> bool:
        """Post a comment on the current post. Returns True if a comment was posted. A post the AI
        judged before the like carries its judgement (`prepared_comment`) to the AI comment hook."""
        try:
            from taktik.core.social_media.instagram.services.comment import CommentBusiness
            comment_business = CommentBusiness(self.device, self.session_manager, self.automation)
            judged: Dict[str, Any] = {'prepared_comment': prepared_comment} if prepared_comment is not None else {}
            comment_result = comment_business.comment_on_post(
                custom_comments=custom_comments,
                config=config,
                username=username,
                **judged,
            )
            # CommentAction's public contract is a result dictionary. Keep a
            # compatibility guard so an optional hook returning the legacy
            # bool shape cannot abort the rest of the profile sequence.
            if not isinstance(comment_result, dict):
                self.logger.warning(
                    "Comment action returned a legacy scalar result; "
                    "treating it as a posted/not-posted flag"
                )
                return bool(comment_result)
            if comment_result.get('commented'):
                # Text-only log: CommentBusiness already logged the "Comment posted"
                # marker (and recorded the COMMENT). A second "Comment posted" line
                # here was double-counted by the front's log parser (4 shown for 2).
                self.logger.success(f"💬 Comment text: '{comment_result.get('comment_text')}'")
                return True
            # Say WHY: a deliberate AI skip (off-niche post, no genuine hook) and a real
            # failure both used to log the same blank line, so a run's log could not tell
            # "the AI declined" from "the comment failed".
            if comment_result.get('excluded'):
                self.logger.info(f"💬 No comment: post left out ({comment_result.get('skip_reason')})")
            elif comment_result.get('skipped'):
                self.logger.info(
                    f"💬 Comment skipped by AI: {comment_result.get('skip_reason') or 'no reason given'}"
                )
            else:
                self.logger.debug(
                    f"Comment not posted (errors={comment_result.get('errors', 0)})"
                )
            return False
        except Exception as e:
            self.logger.error(f"Error commenting: {e}")
            return False

    def _double_tap_like_image(self) -> Optional[bool]:
        """Off a list (the full-screen viewer, its single post), double-tap a varied point in
        the image band of the screen to like it, then read whether the like registered: True,
        False, or None when that cannot be told (the check could not read the screen, or the
        gesture failed). On a list, `_like_framed_post` aims at the framed post's own media instead."""
        try:
            width, height = self.device.get_screen_size()
            image_region = (
                int(width * 0.30), int(height * 0.30),
                int(width * 0.70), int(height * 0.52),
            )
            self.device.human_double_tap(image_region)
            self._human_like_delay('click')
            return self._heart_after_gesture(self.detection_actions.is_post_liked)
        except Exception as e:
            self.logger.warning(f"Double-tap like could not be checked ({e}): unknown")
            return None
    
    def _is_post_already_liked(self) -> Optional[bool]:
        """Is the framed post liked, before the walk decides to like it? On a list, its own row's
        heart says, never the post above's (often the post just liked); when that heart runs under
        the bottom, its row is shown first (`_show_framed_post_heart`), the look at the buttons a
        human takes before a like. Off a list, the viewer's heart.

        None when it cannot be told: the heart cannot be shown, the screen cannot be read, or the
        reading fails. None is not « not liked »: nothing is liked on it, since a tap on the heart
        of a post liked already takes the like back."""
        try:
            target = self._framed_like_target()
            if target is None:
                self.logger.warning("Screen unreadable: whether the post is liked is unknown, no like")
                return None
            if target["list"]:
                if target.get("heart") is None:
                    target = self._show_framed_post_heart(target.get("identity"))
                    if target is None:
                        return None
                return bool(target.get("liked"))
            return self.detection_actions.is_post_liked()
        except Exception as e:
            self.logger.warning(f"Whether the post is liked could not be read ({e}): unknown, no like")
            return None
    
    def _extract_likes_count_from_ui(self, is_reel: bool = None) -> int:
        """Delegate to ui_extractors for likes extraction."""
        return self.ui_extractors.extract_likes_count_from_ui(is_reel=is_reel)
    
    def _extract_comments_count_from_ui(self, is_reel: bool = None) -> int:
        """Delegate to ui_extractors for comments extraction."""
        return self.ui_extractors.extract_comments_count_from_ui(is_reel=is_reel)
    
    def _is_current_post_reel(self) -> bool:
        """Delegate to detection_actions for reel detection."""
        return self.detection_actions.is_reel_post()
