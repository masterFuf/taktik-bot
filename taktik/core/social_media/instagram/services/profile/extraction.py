"""Profile data extraction from Instagram UI via ADB."""

import time
from typing import Dict, Any, List, Optional
from loguru import logger
from taktik.core.shared.actions.optional_call import run_bounded_optional
from taktik.core.social_media.instagram.actions.base.base_business import BaseBusinessAction


#: How long a visited profile is given to load, as the followers and likers runs give theirs.
PROFILE_LOAD_TIMEOUT_S = 8.0
PROFILE_LOAD_POLL_S = 0.4


class ProfileExtraction(BaseBusinessAction):

    
    def __init__(self, device, session_manager=None):
        super().__init__(device, session_manager, automation=None, module_name="profile")
    
    def _photo_of_loaded_profile(self, username: Optional[str]):
        """A photo of the profile once it has loaded, the last one taken when it has not in time.

        On a slow network the page opens blank: its header container is there at once, so being on
        a profile screen proves nothing. The proof is a counter of the header, the same the reading
        asks for. A loaded profile costs no more than its one photo; None when the screen could not
        be read."""
        counters = [
            self.profile_selectors.profile_count_resource_selector(self.device.app_id, resource_id)
            for resource_id in (
                self.profile_selectors.followers_count_value_resource_id,
                self.profile_selectors.following_count_value_resource_id,
                self.profile_selectors.posts_count_value_resource_id,
                self.profile_selectors.followers_count_legacy_resource_id,
                self.profile_selectors.following_count_legacy_resource_id,
                self.profile_selectors.posts_count_legacy_resource_id,
            )
        ]
        started = time.monotonic()
        waited = False
        while True:
            photo = self._turn_photo()
            elapsed = time.monotonic() - started
            if photo is None or self._is_element_present(counters, photo):
                if waited:
                    self.logger.info(f"Profile @{username or '?'} loaded after {elapsed:.1f} s more")
                return photo
            if elapsed >= PROFILE_LOAD_TIMEOUT_S:
                return photo
            waited = True
            time.sleep(PROFILE_LOAD_POLL_S)

    def get_complete_profile_info(self, username: str = None, 
                                 navigate_if_needed: bool = True,
                                 enrich: bool = False,
                                 emit_ipc: bool = True,
                                 save_to_db: bool = True) -> Optional[Dict[str, Any]]:
        try:
            if navigate_if_needed:
                if username:
                    if not self.nav_actions.navigate_to_profile(username):
                        self.logger.error(f"Failed to navigate to @{username}")
                        return None
                else:
                    if not self.nav_actions.navigate_to_profile_tab():
                        self.logger.error("Failed to navigate to own profile")
                        return None
            
            # Quick profile screen check (skip if navigate_if_needed=False, we trust the caller)
            if navigate_if_needed:
                if not self.detection_actions.is_on_profile_screen():
                    self.logger.error("Not on a profile screen")
                    return None
            
            # Short delay for profile to load
            self._random_sleep(0.3, 0.6)
            
            # Flags (private, verified, business) and texts (bio, full name, website, business
            # category, linked accounts, the bio-truncation flag) on ONE photo of the profile: they
            # took one dump each. A screen that could not be read leaves each reader its own try.
            photo = self._photo_of_loaded_profile(username)
            profile_flags = self.detection_actions.get_profile_flags_batch(photo=photo)
            profile_text = self.detection_actions.get_enriched_profile_data(photo=photo)
            original_username = profile_text.get('username')

            # STANDARD per-profile behaviour (NOT "enrichment"): whenever the bio is truncated,
            # ALWAYS click its "… more"/"… plus" expander so the FULL biography is captured. The
            # bio lives on the profile itself — this is distinct from the About-account
            # navigation below (which is the only thing the `enrich` flag now gates).
            # click_bio_more_button no-ops when no truncated bio is on screen, so calls that
            # only read counts pay nothing.
            if profile_text.get('bio_truncated'):
                self.logger.debug("Bio expansion: starting bounded OCR lookup")
                bio_expanded = self.detection_actions.click_bio_more_button(
                    region=profile_text.get('_bio_region')
                )
                self.logger.debug(
                    f"Bio expansion: OCR lookup finished (expanded={bio_expanded})"
                )
                if bio_expanded:
                    self._random_sleep(0.8, 1.2)
                    # Re-extract with the full bio, but keep this optional enhancement
                    # bounded and fail-open: a stalled u2 dump must never freeze the
                    # complete profile pipeline before counters/screenshot/AI.
                    refresh = run_bounded_optional(
                        lambda: self.detection_actions.get_enriched_profile_data(
                            dump_timeout_seconds=5.0
                        ),
                        timeout_seconds=6.0,
                        label="Instagram expanded bio refresh",
                    )
                    new_profile_text = refresh.value or {}

                    # IMPORTANT: clicking "more" might have navigated to a @username link in the
                    # bio — verify we're still on the same profile.
                    new_username = new_profile_text.get('username')
                    if new_username and original_username and new_username.lower() != original_username.lower():
                        self.logger.warning(f"⚠️ Profile changed after 'more' click: {original_username} → {new_username}. Going back.")
                        self.device.press("back")
                        self._random_sleep(0.3, 0.5)
                        # Keep original profile_text (truncated bio is better than wrong profile)
                    elif new_profile_text.get('biography'):
                        profile_text = new_profile_text
                    else:
                        self.logger.warning(
                            "Bio expansion refresh unavailable; keeping truncated bio"
                        )
            
            # Get counts (these are fast, ~300ms each)
            followers_count = self._get_followers_count_robust()
            following_count = self._get_following_count_robust()
            # The header's posts count is also the profile's visible posts: a public profile shows
            # every post it counts. The visit used to count the thumbnails on screen instead, which
            # counted the avatar and the header's other images too (never 0: the filters' "No
            # visible posts" never applied), and showed the grid first, a tap on a profile left on
            # another sub-tab. None when the header cannot be read: unknown, not "no posts".
            posts_count = self._get_posts_count_robust()

            # The proof that the profile has loaded: a counter of its header read. Without one the
            # page is blank (no network, still loading) and nothing on it is a measure: recording
            # it wrote a profile of 0 followers, 0 following and 0 posts (Pixel 3, 2026-09-28).
            if followers_count is None and following_count is None and posts_count is None:
                self.logger.warning(
                    f"Profile @{username or '?'} not loaded: no counter of its header could be read; "
                    "nothing recorded"
                )
                return None

            # Without the action bar, the handle the caller stands on beats the broad on-screen
            # fallback, which can land on a handle mentioned in the bio.
            extracted_username = profile_text.get('username')
            if not extracted_username:
                extracted_username = username or self.detection_actions.get_username_from_profile()
            
            profile_info = {
                'username': extracted_username,
                'full_name': profile_text.get('full_name'),
                'biography': profile_text.get('biography'),
                # A counter that could not be read is unknown (None) down to the base, never 0:
                # a filter set on it refuses the profile as unreadable (`unread_counter_reason`).
                # A 0 read on screen stays 0.
                'followers_count': followers_count,
                'following_count': following_count,
                'posts_count': posts_count,
                'is_private': profile_flags.get('is_private', False),
                'is_verified': profile_flags.get('is_verified', False),
                'is_business': profile_flags.get('is_business', False),
                'follow_button_state': self.click_actions.get_follow_button_state(),
                'has_posts': None if posts_count is None else posts_count > 0,
                'visible_posts_count': posts_count,
                'visible_stories_count': 0  # Skipped — costs 13-20s per profile. Story viewing checks this separately.
            }
            
            # Website / business category / linked accounts come FREE from the enriched dump
            # above (no extra navigation) — always included; they feed AI qualification.
            profile_info['business_category'] = profile_text.get('business_category')
            profile_info['website'] = profile_text.get('website')
            profile_info['linked_accounts'] = profile_text.get('linked_accounts', [])

            # enrich = the HEAVIER "About this account" navigation ONLY (date joined, account
            # based in). Opt-in because it navigates to a separate screen and back (the back
            # press may overshoot), for two fields that are otherwise derivable (e.g. country
            # from the bio / AI). The bio/website/category above never navigate.
            if enrich:
                about_info = self.get_about_account_info()
                if about_info:
                    profile_info['date_joined'] = about_info.get('date_joined')
                    profile_info['account_based_in'] = about_info.get('account_based_in')

                # Safety: verify we're back on the profile page after About navigation.
                if not self.device.xpath(self.profile_selectors.profile_header_container).exists:
                    self.logger.warning("⚠️ Profile page lost after 'About this account' navigation, pressing back")
                    self.device.press("back")
                    self._random_sleep(1.0, 1.5)
            
            # Clean username if necessary
            if profile_info['username']:
                profile_info['username'] = self._clean_username(profile_info['username'])
            
            # Add metadata
            profile_info['extraction_timestamp'] = self.utils.format_duration(0)  # Current time
            # NOTE: get_screen_state_summary() removed for performance - it added ~30s of unnecessary detections
            
            # Detailed log with all profile information
            self.logger.info(f"✅ Profile extracted: @{profile_info['username']} ({profile_info['followers_count']} followers)")
            self.logger.debug(f"📊 Complete profile data @{profile_info['username']}:")
            self.logger.debug(f"  • Full name: {profile_info.get('full_name', 'N/A')}")
            self.logger.debug(f"  • Bio: {profile_info.get('biography', 'N/A')}")
            self.logger.debug(f"  • Posts: {profile_info.get('posts_count', 0)} | "
                            f"Followers: {profile_info.get('followers_count', 0)} | "
                            f"Following: {profile_info.get('following_count', 0)}")
            self.logger.debug(f"  • Private: {profile_info.get('is_private', False)} | "
                            f"Verified: {profile_info.get('is_verified', False)} | "
                            f"Business: {profile_info.get('is_business', False)}")
            self.logger.debug(f"  • Visible posts: {profile_info.get('visible_posts_count', 0)} | "
                            f"Visible stories: {profile_info.get('visible_stories_count', 0)}")
            self.logger.debug(f"  • Follow button state: {profile_info.get('follow_button_state', 'unknown')}")
            
            # Extract profile image (screenshot + crop → base64).
            # Our own connected account (username is None → reached via the profile
            # tab): use the bottom-bar tab avatar — it is overlay-free, unlike the
            # header avatar which carries the story ring and the "Ajouter à la story"
            # (+) badge. Visited profiles (username given) keep the header avatar.
            if username is None:
                profile_pic_base64 = self.detection_actions.extract_own_avatar_from_tab()
            else:
                profile_pic_base64 = self.detection_actions.extract_profile_image()
            if profile_pic_base64:
                profile_info['profile_pic_base64'] = profile_pic_base64
            
            # Save profile to database with actual information
            if save_to_db:
                from taktik.core.social_media.instagram.services.profile.persistence import save_profile_to_database
                save_profile_to_database(profile_info, self.logger)
            
            # Emit profile_captured IPC event for live display in Electron
            if emit_ipc:
                try:
                    from taktik.core.social_media.instagram.actions.base.ipc.emitter import IPCEmitter
                    # Don't include base64 in profile_data (it's sent separately)
                    ipc_profile_data = {k: v for k, v in profile_info.items() if k != 'profile_pic_base64'}
                    IPCEmitter.emit_profile_captured(
                        username=profile_info['username'],
                        profile_data=ipc_profile_data,
                        profile_pic_base64=profile_pic_base64
                    )
                    self.logger.debug(f"📤 profile_captured IPC sent for @{profile_info['username']} (pic={'yes' if profile_pic_base64 else 'no'})")
                except Exception as e:
                    self.logger.warning(f"IPC profile_captured error: {e}")
            
            return profile_info
            
        except Exception as e:
            self.logger.error(f"Profile extraction error: {e}")
            return None
    
    def get_about_account_info(self) -> Optional[Dict[str, Any]]:
        """
        Navigate to 'About this account' page and extract date_joined + account_based_in.
        Must be called when already on a profile screen.
        Returns to the profile screen after extraction.
        """
        from taktik.core.social_media.instagram.ui.selectors.shell.navigation import NAVIGATION_SELECTORS
        from taktik.core.social_media.instagram.ui.selectors.surfaces.profile import PROFILE_SELECTORS
        
        try:
            # Click on username container in action bar to open "About this account"
            clicked = False
            for selector in PROFILE_SELECTORS.about_account_button:
                element = self.device.xpath(selector)
                if element.exists:
                    element.click()
                    self._random_sleep(1.0, 1.5)
                    clicked = True
                    break
            
            if not clicked:
                self.logger.debug("About account button not found")
                return None
            
            # Verify we're on the "About this account" page
            on_about_page = False
            for selector in PROFILE_SELECTORS.about_account_page_indicators:
                if self.device.xpath(selector).exists:
                    on_about_page = True
                    break
            
            if not on_about_page:
                self.logger.debug("Not on 'About this account' page, going back")
                self.device.press("back")
                self._random_sleep(0.3, 0.5)
                return None
            
            about_info = {}
            
            # Extract date joined
            for selector in PROFILE_SELECTORS.about_account_date_joined_value:
                element = self.device.xpath(selector)
                if element.exists:
                    text = element.get_text()
                    if text:
                        about_info['date_joined'] = text.strip()
                        break
            
            # Extract account based in
            for selector in PROFILE_SELECTORS.about_account_based_in_value:
                element = self.device.xpath(selector)
                if element.exists:
                    text = element.get_text()
                    if text:
                        about_info['account_based_in'] = text.strip()
                        break
            
            self.logger.debug(f"📋 About account: {about_info}")
            
            # Go back to profile using existing back button selectors
            back_clicked = False
            for selector in NAVIGATION_SELECTORS.back_buttons:
                back_elem = self.device.xpath(selector)
                if back_elem.exists:
                    back_elem.click()
                    self._random_sleep(0.5, 1.0)
                    back_clicked = True
                    break
            
            if not back_clicked:
                self.device.press("back")
                self._random_sleep(0.5, 1.0)
            
            return about_info if about_info else None
            
        except Exception as e:
            self.logger.debug(f"Error getting about account info: {e}")
            try:
                self.device.press("back")
                self._random_sleep(0.3, 0.5)
            except Exception:
                pass
            return None
    
    def navigate_and_extract_profile(self, username: str, 
                                   max_retries: int = 3) -> Optional[Dict[str, Any]]:
        for attempt in range(max_retries):
            try:
                self.logger.debug(f"Attempt {attempt + 1}/{max_retries} for @{username}")
                
                if not self.nav_actions.navigate_to_profile(username):
                    if attempt < max_retries - 1:
                        self._human_like_delay('navigation')
                        continue
                    else:
                        return None
                
                profile_info = self.get_complete_profile_info(navigate_if_needed=False)
                if profile_info:
                    return profile_info
                
                if attempt < max_retries - 1:
                    self._human_like_delay('navigation')
                
            except Exception as e:
                self.logger.debug(f"Error attempt {attempt + 1}: {e}")
                if attempt < max_retries - 1:
                    self._human_like_delay('navigation')
        
        return None
    
    def batch_extract_profiles(self, usernames: List[str], 
                             max_profiles: int = None) -> List[Dict[str, Any]]:
        profiles = []
        processed_count = 0
        
        if max_profiles:
            usernames = usernames[:max_profiles]
        
        self.logger.info(f"Batch extraction of {len(usernames)} profiles")
        
        for i, username in enumerate(usernames):
            try:
                self.logger.debug(f"[{i+1}/{len(usernames)}] Extraction @{username}")
                
                profile_info = self.navigate_and_extract_profile(username)
                if profile_info:
                    profiles.append(profile_info)
                    processed_count += 1
                    
                    # Log de progression
                    if processed_count % 10 == 0:
                        self.logger.info(f"📊 {processed_count} profils extraits")
                
                # Pause between profiles
                self._human_like_delay('navigation')
                
            except Exception as e:
                self.logger.error(f"Erreur extraction @{username}: {e}")
                continue
        
        self.logger.info(f"✅ Extraction terminée: {len(profiles)} profils extraits")
        return profiles
    
    @staticmethod
    def _count_of_value_node(count_text: Optional[str]) -> Optional[int]:
        """The number a header's value node shows, 0 included; None when its text holds no digit.

        The number parser answers 0 for a text without digits too, so the readers kept only a count
        above 0 and dropped a real « 0 » (a new account: « 0 follower »), then said « unknown »."""
        if not count_text or not any(character.isdigit() for character in count_text):
            return None
        from taktik.core.social_media.instagram.ui.extractors import parse_number_from_text
        return parse_number_from_text(count_text)

    def _get_followers_count_robust(self, swipe_up_if_needed: bool = False) -> Optional[int]:
        """The followers count of the profile's header; None when the header cannot be read
        (never a 0 that would say the profile has no followers)."""
        self.logger.debug("Attempting to get followers count (robust method)...")
        
        try:
            # Way 1: try the specific resource-id
            element = self.device.find(
                resourceId=f"{self.device.app_id}:id/{self.profile_selectors.followers_count_value_resource_id}"
            )
            if element and hasattr(element, 'exists') and element.exists:
                count_text = element.get_text()
                counted = self._count_of_value_node(count_text)
                if counted is not None:
                    return counted
            
            followers = self._get_count_from_element_robust(
                element_type='id',
                resource_id=self.profile_selectors.followers_count_legacy_resource_id
            )
            
            if followers is not None:
                self.logger.debug(f"Followers count found via resource ID: {followers}")
                return followers
            
            followers = self._get_count_from_element_robust(
                element_type='text',
                text=self.profile_selectors.followers_count_text_label
            )
            
            if followers is not None:
                self.logger.debug(f"Followers count found via text: {followers}")
                return followers
            
            followers = self._get_count_from_element_robust(
                element_type='description',
                description=self.profile_selectors.followers_count_description_label
            )
            
            if followers is not None:
                self.logger.debug(f"Followers count found via description: {followers}")
                return followers
            
            if swipe_up_if_needed:
                self.logger.debug("Followers count not found, attempting to scroll...")
                self.device.swipe_up()
                time.sleep(1)
                return self._get_followers_count_robust(swipe_up_if_needed=False)
            
            self.logger.warning("Unable to find followers count: unknown")
            return None
            
        except Exception as e:
            self.logger.error(f"Error retrieving followers count, unknown: {e}")
            return None
    
    def _get_following_count_robust(self, swipe_up_if_needed: bool = False) -> Optional[int]:
        """The following count of the profile's header; None when the header cannot be read."""
        self.logger.debug("Attempting to get following count (robust method)...")
        
        try:
            element = self.device.find(
                resourceId=f"{self.device.app_id}:id/{self.profile_selectors.following_count_value_resource_id}"
            )
            if element and hasattr(element, 'exists') and element.exists:
                count_text = element.get_text()
                counted = self._count_of_value_node(count_text)
                if counted is not None:
                    return counted
            
            following = self._get_count_from_element_robust(
                element_type='id',
                resource_id=self.profile_selectors.following_count_legacy_resource_id
            )
            
            if following is not None:
                self.logger.debug(f"Following count found via resource ID: {following}")
                return following
            
            following = self._get_count_from_element_robust(
                element_type='text',
                text=self.profile_selectors.following_count_text_label
            )
            
            if following is not None:
                self.logger.debug(f"Following count found via text: {following}")
                return following
            
            self.logger.warning("Unable to find following count: unknown")
            return None
            
        except Exception as e:
            self.logger.error(f"Error retrieving following count, unknown: {e}")
            return None
    
    def _get_posts_count_robust(self, swipe_up_if_needed: bool = False) -> Optional[int]:
        """The posts count of the profile's header; None when the header cannot be read (never a
        0 that would say the profile has no posts)."""
        self.logger.debug("Attempting to get posts count (robust method)...")
        
        try:
            element = self.device.find(
                resourceId=f"{self.device.app_id}:id/{self.profile_selectors.posts_count_value_resource_id}"
            )
            if element and hasattr(element, 'exists') and element.exists:
                count_text = element.get_text()
                counted = self._count_of_value_node(count_text)
                if counted is not None:
                    return counted
            
            posts = self._get_count_from_element_robust(
                element_type='id',
                resource_id=self.profile_selectors.posts_count_value_resource_id
            )
            
            if posts is not None:
                self.logger.debug(f"Posts count found via resource ID: {posts}")
                return posts
            
            posts = self._get_count_from_element_robust(
                element_type='id',
                resource_id=self.profile_selectors.posts_count_legacy_resource_id
            )
            
            if posts is not None:
                self.logger.debug(f"Posts count found via old ID: {posts}")
                return posts
            
            posts = self._get_count_from_element_robust(
                element_type='text',
                text=self.profile_selectors.posts_count_text_label
            )
            
            if posts is not None:
                self.logger.debug(f"Posts count found via text: {posts}")
                return posts
            
            self.logger.warning("Unable to find posts count: unknown")
            return None

        except Exception as e:
            self.logger.error(f"Error retrieving posts count, unknown: {e}")
            return None
    
    def _get_count_from_element_robust(self, element_type: str, resource_id: str = None, text: str = None, description: str = None) -> Optional[int]:
        try:
            from taktik.core.social_media.instagram.ui.extractors import parse_number_from_text
            
            if element_type == 'id' and resource_id:
                element = self.device.xpath(
                    self.profile_selectors.profile_count_resource_selector(self.device.app_id, resource_id)
                )
            elif element_type == 'text' and text:
                element = self.device.xpath(self.profile_selectors.profile_count_text_selector(text))
            elif element_type == 'description' and description:
                element = self.device.xpath(self.profile_selectors.profile_count_description_selector(description))
            else:
                return None
                
            if element.exists:
                text = element.get_text()
                if text:
                    return parse_number_from_text(text)
        except Exception as e:
            self.logger.debug(f"Error extracting count: {e}")
            
        return None
