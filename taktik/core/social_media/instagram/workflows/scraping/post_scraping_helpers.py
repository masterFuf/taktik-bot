"""Post-level scraping helpers: open posts, detect reels, extract likers/commenters."""

import time
from typing import TYPE_CHECKING, Dict, Any, List, Optional
from rich.console import Console

from taktik.core.social_media.instagram.ui.extractors import username_from_media_label
from taktik.core.social_media.instagram.ui.selectors.shell.navigation import BUTTON_SELECTORS
from taktik.core.social_media.instagram.ui.selectors.surfaces.hashtag import HASHTAG_SELECTORS
from taktik.core.social_media.instagram.ui.selectors.surfaces.post import (
    POST_COMMENTS_SELECTORS,
    POST_GRID_SELECTORS,
    POST_LIKERS_SELECTORS,
)
from taktik.core.shared.behavior.tap import tap_element_human
from taktik.core.social_media.instagram.actions.atomic.interaction.bottom_sheet import dismiss_bottom_sheet
from taktik.core.social_media.instagram.workflows.common.detection import (
    is_comments_view_open,
    is_in_post_view,
    is_likers_popup_open,
)
from taktik.core.social_media.instagram.workflows.common.post_navigation import open_first_post_of_profile, get_post_url_from_share
from taktik.core.social_media.instagram.workflows.scraping.list_strategy import make_commenters_strategy, make_likers_strategy

if TYPE_CHECKING:
    from taktik.core.social_media.instagram.ui.extractors import InstagramUIExtractors

console = Console()


class ScrapingPostHelpersMixin:
    """Mixin: post opening, reel detection, likers/commenters extraction."""

    #: The host's extractors, built with the reader of the framed post (`ScrapingWorkflow`):
    #: declared here as an interface would be, set by the host.
    ui_extractors: "InstagramUIExtractors"

    def _scrape_post_likers_commenters(
        self, 
        target_username: str, 
        max_count: int,
        scrape_likers: bool = True,
        scrape_commenters: bool = False
    ) -> List[Dict[str, Any]]:
        """
        Scrape likers and/or commenters from the first post of a target profile.
        
        Args:
            target_username: Username of the target profile (already navigated to)
            max_count: Maximum number of profiles to scrape
            scrape_likers: Whether to scrape likers
            scrape_commenters: Whether to scrape commenters
            
        Returns:
            List of scraped profiles
        """
        scraped_profiles = []
        enrich_profiles = self.config.get('enrich_profiles', False)
        
        try:
            # Open first post using the same logic as like.py
            if not self._open_first_post_of_profile():
                self.logger.warning(f"Could not open first post for @{target_username}")
                return scraped_profiles
            
            # Scrape likers if enabled
            if scrape_likers and len(scraped_profiles) < max_count:
                console.print(f"[cyan]❤️ Scraping likers...[/cyan]")
                likers = self._scrape_post_likers(
                    max_count=max_count - len(scraped_profiles),
                    source_name=target_username,
                    enrich_on_the_fly=enrich_profiles
                )
                scraped_profiles.extend(likers)
                self.logger.info(f"Scraped {len(likers)} likers from @{target_username}'s post")
            
            # Scrape commenters if enabled
            if scrape_commenters and len(scraped_profiles) < max_count:
                console.print(f"[cyan]💬 Scraping commenters...[/cyan]")
                commenters = self._scrape_post_commenters(
                    max_count=max_count - len(scraped_profiles),
                    source_name=target_username,
                    enrich_on_the_fly=enrich_profiles
                )
                # Filter out duplicates
                existing_usernames = {p['username'] for p in scraped_profiles}
                new_commenters = [c for c in commenters if c['username'] not in existing_usernames]
                scraped_profiles.extend(new_commenters)
                self.logger.info(f"Scraped {len(new_commenters)} unique commenters from @{target_username}'s post")
            
            # Go back to profile
            self.device.press("back")
            time.sleep(1)
            
        except Exception as e:
            self.logger.error(f"Error scraping post likers/commenters: {e}")
            self.device.press("back")
        
        return scraped_profiles

    def _open_first_post_of_profile(self) -> bool:
        """Open the first post of the current profile."""
        console.print(f"[dim]📸 Looking for first post...[/dim]")
        return open_first_post_of_profile(self.device, self.logger)

    def _get_post_url(self) -> Optional[str]:
        """Get the Instagram URL of the currently open post via the Share button."""
        return get_post_url_from_share(self.device, self.logger, extractors=self.ui_extractors)

    def _read_open_post_author(self) -> Optional[str]:
        """Who the open post is by: its header on a list of posts, its media label in the Reel
        viewer. None when neither names a handle."""
        author = self.scroll_actions.framed_post_author()
        if author:
            return author
        label = self.device.xpath(HASHTAG_SELECTORS.reel_author_container[0])
        if not label.exists:
            return None
        return username_from_media_label(label.info.get('contentDescription'))

    def _is_in_post_view(self) -> bool:
        """Check if we're in a post view."""
        return is_in_post_view(self.device, self.logger)

    def _scrape_post_likers(
        self, 
        max_count: int, 
        source_name: str,
        enrich_on_the_fly: bool = False
    ) -> List[Dict[str, Any]]:
        """Scrape likers from the current post."""
        scraped = []
        
        try:
            # Try to open likers list
            # IMPORTANT: Click on "Liked by" at the START of the phrase, NOT on the username
            # The full text is "Liked by username and others" - clicking username goes to profile
            likers_opened = False
            
            # First priority: Click on "Liked by" / "Aimé par" text at the beginning
            liked_by_selectors = POST_LIKERS_SELECTORS.liked_by_selectors
            
            for selector in liked_by_selectors:
                element = self.device.xpath(selector)
                if element.exists:
                    self.logger.debug(f"Found 'Liked by' element: {selector}")
                    # Click on the left side of the element (where "Liked by" is)
                    bounds = element.info.get('bounds', {})
                    if bounds:
                        # Click on the left 20% of the element to hit "Liked by"
                        left = bounds.get('left', 0)
                        top = bounds.get('top', 0)
                        bottom = bounds.get('bottom', 0)
                        click_x = left + 40  # 40 pixels from left edge
                        click_y = (top + bottom) // 2
                        self.device.click(click_x, click_y)
                        self.logger.debug(f"Clicked at ({click_x}, {click_y}) - left side of 'Liked by'")
                    else:
                        element.click()
                    time.sleep(2)
                    likers_opened = True
                    break
            
            if not likers_opened:
                # Second priority: Try clicking on the like count directly (e.g., "1,234 likes")
                like_count_selectors = POST_LIKERS_SELECTORS.like_count_selectors
                for selector in like_count_selectors:
                    element = self.device.xpath(selector)
                    if element.exists:
                        self.logger.debug(f"Found like count element: {selector}")
                        element.click()
                        time.sleep(2)
                        likers_opened = True
                        break
            
            if not likers_opened:
                self.logger.warning("Could not open likers list")
                return scraped
            
            # Now scrape the likers list
            scraped = self._scrape_list(
                max_count=max_count,
                source_type='POST_LIKERS',
                source_name=source_name,
                total_available=max_count,
                enrich_on_the_fly=enrich_on_the_fly,
                strategy=make_likers_strategy(self),
            )
            
            self._close_likers_sheet()

        except Exception as e:
            self.logger.error(f"Error scraping post likers: {e}")
        
        return scraped

    def _close_likers_sheet(self) -> bool:
        """Close the likers sheet and stay on the post: a Back too many leaves the post, then the
        grid. The sheet expanded by the scroll takes two (the first one folds it)."""
        return dismiss_bottom_sheet(
            self.device, lambda: is_likers_popup_open(self.device, self.logger), log=self.logger)

    def _close_comments_sheet(self) -> bool:
        """Close the comments sheet and stay on the post, as `_close_likers_sheet` does."""
        return dismiss_bottom_sheet(
            self.device, lambda: is_comments_view_open(self.device, self.logger), log=self.logger)

    def _scrape_post_commenters(
        self, 
        max_count: int, 
        source_name: str,
        enrich_on_the_fly: bool = False,
        source_post_url: str = None,
        post_author: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Scrape commenters from the current post.

        Opens the comments popup, then delegates to the generic `_scrape_list`
        loop with a commenters-specific strategy. This gives commenters the
        exact same enrichment / AI / dedup / IPC behaviour as likers.
        """
        scraped = []

        try:
            # The framed post's own comment button: the first one of the screen can be the post
            # above's, whose commenters would be filed under this post.
            comment_button = self.ui_extractors.framed_post_element(
                BUTTON_SELECTORS.comment_button, "comment button", logger_instance=self.logger)
            if comment_button is None:
                self.logger.warning("Could not open comments")
                return scraped
            comment_button.click()
            time.sleep(2)

            # Check for 'No comments yet' empty state — close popup and bail out
            if self.device.xpath(POST_COMMENTS_SELECTORS.comment_empty_state_view).exists:
                self.logger.info("Post has no comments — closing popup and skipping commenters")
                self._close_comments_sheet()
                return scraped

            # Delegate to the unified scraping loop with the commenters strategy.
            scraped = self._scrape_list(
                max_count=max_count,
                source_type='POST_COMMENTER',
                source_name=source_name,
                total_available=max_count,
                enrich_on_the_fly=enrich_on_the_fly,
                source_post_url=source_post_url,
                strategy=make_commenters_strategy(self),
                post_author=post_author,
            )

            self._close_comments_sheet()

        except Exception as e:
            self.logger.error(f"Error scraping post commenters: {e}")

        return scraped

    def _click_next_post(self, seen_positions: set = None) -> bool:
        """Click on the next unseen post in the hashtag/explore grid.

        Args:
            seen_positions: optional set of (left, top) tuples already clicked.
                Each selected element's position is added before clicking so
                subsequent calls skip it.  Pass the same set across iterations
                to advance through the grid without re-clicking the same post.

        Returns:
            True if a (new) post was clicked, False if no more posts are visible.
        """
        for selector in POST_GRID_SELECTORS.hashtag_post_selectors:
            try:
                elements = self.device.xpath(selector).all()
                if not elements:
                    continue

                for element in elements:
                    pos_key = None
                    try:
                        bounds = element.info.get('bounds', {})
                        pos_key = (bounds.get('left', 0), bounds.get('top', 0))
                    except Exception:
                        pass

                    # Skip posts we have already processed this session
                    if seen_positions is not None and pos_key and pos_key in seen_positions:
                        continue

                    if seen_positions is not None and pos_key:
                        seen_positions.add(pos_key)
                    # Humanized tap within the grid thumbnail bounds, fallback to centre click.
                    if not tap_element_human(self.device, element, logger=self.logger):
                        element.click()
                    return True

                # All visible elements for this selector were already seen
                return False

            except Exception:
                continue

        return False
