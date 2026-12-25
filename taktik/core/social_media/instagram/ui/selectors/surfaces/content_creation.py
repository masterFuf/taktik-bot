from typing import Dict, List, Optional, Any, Union
from dataclasses import dataclass, field

from taktik.core.social_media.instagram.ui.selectors.locales import L

@dataclass
class ContentCreationSelectors:
    """Selectors for content creation (posts, stories, reels)."""
    
    # === Tab de création ===
    creation_tab: str = 'com.instagram.android:id/creation_tab'

    # Create "+" button: the bottom bar entry when present, otherwise the button at the top
    # left of the home header. IG 410 draws that header two ways, chosen by Instagram's servers:
    # an unnamed clickable ImageView in `action_bar_buttons_container_left`, or a Button
    # `action_bar_left_button` beside the Instagram logo (Pixel 3, French). The logo
    # is required: the same place holds other buttons on other screens.
    create_button_xpaths: List[str] = field(default_factory=lambda: [
        '//*[contains(@resource-id, "creation_tab")]',
        '//*[contains(@resource-id, "action_bar_buttons_container_left")]//android.widget.ImageView[@clickable="true"]',
        '//*[contains(@resource-id, "action_bar")][.//*[contains(@resource-id, "title_logo")]]'
        '/*[contains(@resource-id, "action_bar_left_button")]',
    ])
    @property
    def create_button_texts(self) -> List[str]:
        return L("content_creation.create_button_texts")
    
    # === Galerie ===
    gallery_grid_item: str = 'com.instagram.android:id/gallery_grid_item_thumbnail'
    gallery_grid_item_selection_circle: str = 'com.instagram.android:id/gallery_grid_item_selection_circle'
    # A thumbnail selection state is exposed in the content-desc, NOT through the
    # selection circle, which exists for every grid item in multi-select mode.
    #   selected     -> "Selected media number N <type> thumbnail created on ..."
    #                   "Contenus multimédias sélectionnés : N Miniature de la photo du ..."
    #   not selected -> "Unselected <type> thumbnail ...", "Désélectionné Miniature ..."
    # N is the page of the carousel, in tap order.
    @property
    def selected_media_descriptions(self) -> List[str]:
        return L("content_creation.selected_media_descriptions")

    # The grid, and the camera tile it draws before the newest media: the only sign that the grid is
    # at its top, where a position names a media.
    gallery_grid_view: str = 'com.instagram.android:id/media_picker_grid_view'
    gallery_camera_tile: str = 'com.instagram.android:id/gallery_picker_grid_item_container'
    gallery_preview_button: str = 'com.instagram.android:id/gallery_preview_button'
    multi_select_slide_button_alt: str = 'com.instagram.android:id/multi_select_slide_button_alt'
    # Over the preview, gone in multi-select mode: from the square crop, back at every opening of
    # the gallery, to the whole media. Its `checked` stays false in both states.
    crop_toggle_button: str = 'com.instagram.android:id/croptype_toggle_button'
    view_group_class_name: str = "android.view.ViewGroup"
    
    # === Boutons de popup ===
    primary_button: str = 'com.instagram.android:id/primary_button'
    auxiliary_button: str = 'com.instagram.android:id/auxiliary_button'
    bb_primary_action: str = 'com.instagram.android:id/bb_primary_action'
    # Information windows over the story editor: `POPUP_SELECTORS.information_window*`.

    # === Feed story tray (second way to post a story: from the feed) ===
    # The first bubble of the tray is our own: label "Your story", badge `reel_empty_badge`
    # (content-desc "Add to story"). On IG 410 the badge stays while a story of ours is up.
    reels_tray_container: str = 'com.instagram.android:id/reels_tray_container'
    reel_empty_badge: str = 'com.instagram.android:id/reel_empty_badge'
    # Our own bubble in the tray: the `outer_container` with that label or badge, its avatar in
    # `avatar_view`. The dumps without the badge all show the avatar cut by the scroll (6 px tall
    # or absent), so the bubble is only read on an avatar seen whole.
    tray_item_container: str = 'com.instagram.android:id/outer_container'
    tray_avatar_view: str = 'com.instagram.android:id/avatar_view'
    # The ring of a bubble: present on every bubble with a story, the only node that tells ours
    # is up (phone dumps IG 410, story up then deleted: badge and content-desc unchanged). Lab
    # corpus IG 410: all 917 other bubbles seen whole carry it; ours whole: 394 without, 13 with.
    tray_story_ring: str = 'com.instagram.android:id/seen_state'

    # === Upload in progress, after the share (Lab dumps `publish.tap_share`, IG 410) ===
    # Post and carousel: the pending row at the top of the feed ("Posting to ...", "Keep Instagram
    # open to finish posting..."). Reel: the upload snackbar of the Reels tab ("Sharing to Reels...").
    row_pending_container: str = 'com.instagram.android:id/row_pending_container'
    upload_snackbar_container: str = 'com.instagram.android:id/upload_snackbar_container'

    # === Navigation création ===
    next_button: str = 'com.instagram.android:id/next_button_textview'
    creation_next_button: str = 'com.instagram.android:id/creation_next_button'
    share_button: str = 'com.instagram.android:id/share_button'
    share_footer_button: str = 'com.instagram.android:id/share_footer_button'
    bb_primary_action_container: str = 'com.instagram.android:id/bb_primary_action_container'
    clips_right_action_button: str = 'com.instagram.android:id/clips_right_action_button'
    draft_headline: str = 'com.instagram.android:id/igds_headline_headline'
    draft_body: str = 'com.instagram.android:id/igds_headline_body'

    # Create destination tabs: POST / REEL / STORY.
    cam_dest_feed: str = 'com.instagram.android:id/cam_dest_feed'
    cam_dest_clips: str = 'com.instagram.android:id/cam_dest_clips'
    cam_dest_story: str = 'com.instagram.android:id/cam_dest_story'

    @property
    def next_texts(self) -> List[str]:
        return L("content_creation.next_texts")

    @property
    def publish_texts(self) -> List[str]:
        return L("content_creation.publish_texts")

    @property
    def story_publish_texts(self) -> List[str]:
        return L("content_creation.story_publish_texts")

    @property
    def gallery_texts(self) -> List[str]:
        return L("content_creation.gallery_texts")

    @property
    def your_story_texts(self) -> List[str]:
        return L("content_creation.your_story_texts")

    # "Ajouter à la story" — the SAME label appears on the feed tray's empty-ring badge and on
    # the share sheet's external reshare row (real dump `post.open_share`, IG v410). One key,
    # both surfaces: they are the same affordance and must not drift apart.
    @property
    def add_to_story_texts(self) -> List[str]:
        return L("content_creation.add_to_story_texts")

    # "OK" is identical in both languages -> neutral.
    _popup_button_texts_base: List[str] = field(default_factory=lambda: [
        "OK",
    ])

    @property
    def popup_button_texts(self) -> List[str]:
        return self._popup_button_texts_base + L("content_creation.popup_button_texts")

    @property
    def caption_placeholder_texts(self) -> List[str]:
        return L("content_creation.caption_placeholder_texts")

    @property
    def location_button_texts(self) -> List[str]:
        return L("content_creation.location_button_texts")
    edit_text_class_name: str = "android.widget.EditText"
    text_view_class_name: str = "android.widget.TextView"

    @property
    def next_descriptions(self) -> List[str]:
        return L("content_creation.next_descriptions")

    @property
    def edit_video_indicators(self) -> List[str]:
        return L("content_creation.edit_video_indicators")

    edit_video_next_to_clips_pattern: str = r'content-desc="next".{0,400}clips_right_action_button'

    @property
    def post_type_texts(self) -> List[str]:
        return L("content_creation.post_type_texts")

    # "REEL"/"Reels"/"REELS" et "STORY" = termes de marque identiques EN/FR -> neutres.
    reel_type_texts: List[str] = field(default_factory=lambda: [
        "REEL",
        "Reels",
        "REELS",
    ])

    story_type_texts: List[str] = field(default_factory=lambda: [
        "STORY",
    ])

    @property
    def reel_draft_headlines(self) -> List[str]:
        return L("content_creation.reel_draft_headlines")

    @property
    def reel_draft_bodies(self) -> List[str]:
        return L("content_creation.reel_draft_bodies")

    @property
    def reel_draft_start_new_texts(self) -> List[str]:
        return L("content_creation.reel_draft_start_new_texts")

    # === Text fields ===
    caption_text_view: str = 'com.instagram.android:id/caption_text_view'
    caption_input_text_view: str = 'com.instagram.android:id/caption_input_text_view'
    # "OK"/"Done" button of the fullscreen caption editor (top-right action bar): the
    # composer opens a dedicated editor when the caption field is tapped, and validating
    # returns to the composer. Pressing back does not close the custom keyboard.
    caption_done_button: str = 'com.instagram.android:id/action_bar_button_text'
    soft_input_window_class_name: str = "android.inputmethodservice.SoftInputWindow"
    
    # === Feed interactions ===
    feed_like_button: str = 'com.instagram.android:id/row_feed_button_like'
    feed_profile_name: str = 'com.instagram.android:id/row_feed_photo_profile_name'

    @property
    def gallery_image_container_selector(self) -> Dict[str, Any]:
        return {"className": self.view_group_class_name, "clickable": True}

    @property
    def location_search_field_selector(self) -> Dict[str, str]:
        return {"className": self.edit_text_class_name}

    @property
    def location_first_result_selector(self) -> Dict[str, Any]:
        return {"className": self.text_view_class_name, "instance": 0}

    @property
    def keyboard_window_selector(self) -> Dict[str, str]:
        return {"className": self.soft_input_window_class_name}

    def hashtag_result_selectors(self, hashtag: str) -> List[str]:
        # Never the search field: it holds the query, hence the same text.
        return [
            f'//*[contains(@text, "#{hashtag}") '
            'and not(contains(@resource-id, "action_bar_search_edit_text"))]',
            '//*[contains(@resource-id, "hashtag")]',
        ]

    # === XPath builders for the publish flow (selector-only, clone-agnostic) ===
    # The publish workflow consumes these named groups so no XPath string is ever
    # built inside the workflow code (selectors stay owned by this module).

    @staticmethod
    def _rid_xpath(resource_id: str) -> str:
        """XPath matching a resource-id by suffix (works across clone packages)."""
        return f'//*[contains(@resource-id, "{resource_id.split("/")[-1]}")]'

    @staticmethod
    def _indexed_rid_xpath(resource_id: str, index: int = 1) -> str:
        return f'(//*[contains(@resource-id, "{resource_id.split("/")[-1]}")])[{index}]'

    @staticmethod
    def _text_xpaths(texts: List[str]) -> List[str]:
        """XPath list matching any text or content-desc label."""
        out: List[str] = []
        for t in texts:
            out.append(f'//*[@text="{t}"]')
            out.append(f'//*[@content-desc="{t}"]')
        return out

    def create_button_flow_xpaths(self) -> List[str]:
        """Open-creation ("+") selectors: structural action-bar button or Create label."""
        return list(self.create_button_xpaths) + self._text_xpaths(self.create_button_texts)

    def draft_dismiss_xpaths(self) -> List[str]:
        """'Keep editing your draft?' -> Start new video (optional modal)."""
        return [self._rid_xpath(self.auxiliary_button)] + self._text_xpaths(self.reel_draft_start_new_texts)

    def first_gallery_item_xpath(self) -> str:
        """First (most recent) gallery thumbnail."""
        return self._indexed_rid_xpath(self.gallery_grid_item, 1)

    def gallery_item_xpath(self, index: int = 1) -> str:
        """The Nth gallery thumbnail (1-based)."""
        return self._indexed_rid_xpath(self.gallery_grid_item, index)

    def gallery_grid_view_xpath(self) -> str:
        return self._rid_xpath(self.gallery_grid_view)

    def gallery_camera_tile_xpath(self) -> str:
        return self._rid_xpath(self.gallery_camera_tile)

    def gallery_items_from_top_xpath(self) -> str:
        """The thumbnails that follow the camera tile, newest first. Nothing when the grid is scrolled
        past it: the first thumbnail on screen is then an older media."""
        return (f'{self.gallery_camera_tile_xpath()}'
                f'/following::*[contains(@resource-id, "{self.gallery_grid_item.split("/")[-1]}")]')

    def gallery_item_from_top_xpath(self, index: int) -> str:
        """The Nth newest media of the gallery (1-based), while the grid is at its top."""
        return f'({self.gallery_items_from_top_xpath()})[{index}]'

    def selected_media_xpath(self) -> str:
        """All gallery thumbnails currently selected (carousel multi-select).

        Selection is read from the thumbnail content-desc ("Selected media number N")
        which is the only reliable per-item signal: the selection_circle view exists
        for every thumbnail in multi-select mode, so it cannot be counted."""
        return f'//*[{self._selected_media_predicate()}]'

    def _selected_media_predicate(self) -> str:
        return " or ".join(f'contains(@content-desc, "{text}")' for text in self.selected_media_descriptions)

    def carousel_page_of(self, content_desc: Optional[str]) -> Optional[int]:
        """The carousel page Instagram gave a gallery thumbnail, None when it is not selected."""
        for text in self.selected_media_descriptions:
            _before, label, after = (content_desc or "").partition(text)
            if label:
                return next((int(word) for word in after.split() if word.isdigit()), None)
        return None

    def gallery_item_selected_xpath(self, index: int = 1) -> str:
        """The Nth gallery thumbnail, matched ONLY when it is currently selected.

        Used to skip an already-selected thumbnail (re-tapping deselects it)."""
        base = self._indexed_rid_xpath(self.gallery_grid_item, index)
        return f'{base}[{self._selected_media_predicate()}]'

    def gallery_grid_xpaths(self) -> List[str]:
        """Presence probe for the gallery grid (any thumbnail visible)."""
        return [self._rid_xpath(self.gallery_grid_item)]

    def multi_select_xpaths(self) -> List[str]:
        """Enable carousel multi-select in the gallery."""
        return [self._rid_xpath(self.multi_select_slide_button_alt)] + self._text_xpaths(
            ["Select multiple", "Select multiple button", "Sélectionner plusieurs"]
        )

    def crop_toggle_xpath(self) -> str:
        """The button of the gallery preview that shows the media whole."""
        return self._rid_xpath(self.crop_toggle_button)

    def post_tab_xpaths(self) -> List[str]:
        """POST destination tab (feed post / carousel)."""
        return [self._rid_xpath(self.cam_dest_feed)] + self._text_xpaths(self.post_type_texts)

    def reel_tab_xpaths(self) -> List[str]:
        """REEL destination tab."""
        return [self._rid_xpath(self.cam_dest_clips)] + self._text_xpaths(self.reel_type_texts)

    def story_mode_xpaths(self) -> List[str]:
        """STORY destination tab/mode in the create surface."""
        return [self._rid_xpath(self.cam_dest_story)] + self._text_xpaths(self.story_type_texts)

    def destination_tab_xpaths(self, post_type: str) -> List[str]:
        """Destination tab selectors for a given publish type (POST/REEL/STORY)."""
        if post_type == "reel":
            return self.reel_tab_xpaths()
        if post_type == "story":
            return self.story_mode_xpaths()
        # post + carousel both publish to the feed (POST tab)
        return self.post_tab_xpaths()

    def story_publish_xpaths(self) -> List[str]:
        """'Your story' / Share button to publish a story."""
        return self._text_xpaths(self.story_publish_texts)

    def feed_story_tray_add_xpaths(self) -> List[str]:
        """2nd story-entry method: add a story directly from the feed reels tray.

        The first tray bubble is our own story; tapping it opens story creation. We
        anchor on the empty-ring '+' badge (content-desc 'Add to story') and the
        'Your story' label, with the badge resource-id as fallback."""
        return (
            self._text_xpaths(self.add_to_story_texts)
            + self._text_xpaths(self.your_story_texts)
            + [self._rid_xpath(self.reel_empty_badge)]
        )

    def own_story_bubble_xpath(self) -> str:
        """Our own bubble of the feed tray, found by its "Your story" label or its badge."""
        marks = [f'.//*[@text="{t}"]' for t in self.your_story_texts]
        marks.append(f'.//*[contains(@resource-id, "{self.reel_empty_badge.split("/")[-1]}")]')
        return (
            f'{self._rid_xpath(self.reels_tray_container)}'
            f'//*[contains(@resource-id, "{self.tray_item_container.split("/")[-1]}")][{" or ".join(marks)}]'
        )

    def own_story_avatar_xpath(self) -> str:
        """The avatar of our own bubble: its bounds tell whether the bubble is seen whole."""
        return (
            f'({self.own_story_bubble_xpath()}'
            f'//*[contains(@resource-id, "{self.tray_avatar_view.split("/")[-1]}")])[1]'
        )

    def own_story_ring_xpath(self) -> str:
        """The ring of our own bubble: a story of ours is up."""
        return (
            f'{self.own_story_bubble_xpath()}'
            f'//*[contains(@resource-id, "{self.tray_story_ring.split("/")[-1]}")]'
        )

    def pending_upload_xpaths(self) -> List[str]:
        """What Instagram shows while a post, carousel or reel is still uploading."""
        return [self._rid_xpath(self.row_pending_container), self._rid_xpath(self.upload_snackbar_container)]

    def gallery_open_xpaths(self) -> List[str]:
        """Open the gallery picker from the create camera (bottom-left preview button)."""
        return [self._rid_xpath(self.gallery_preview_button)] + self._text_xpaths(self.gallery_texts)

    def composer_xpaths(self) -> List[str]:
        """Caption composer field (presence => composer screen reached)."""
        return [self._rid_xpath(self.caption_input_text_view), self._rid_xpath(self.caption_text_view)]

    def caption_confirm_xpaths(self) -> List[str]:
        """'OK'/'Done' button of the full-screen caption editor (returns to the composer)."""
        return self._text_xpaths(["OK", "Done", "Terminé", "Termine"]) + [self._rid_xpath(self.caption_done_button)]

    def next_button_xpaths(self) -> List[str]:
        """Next button (gallery -> filters -> composer)."""
        return [
            self._rid_xpath(self.creation_next_button),
            self._rid_xpath(self.next_button),
        ] + self._text_xpaths(self.next_texts)

    def post_selection_ok_xpaths(self) -> List[str]:
        """Optional post-selection 'OK' modal."""
        return [self._rid_xpath(self.bb_primary_action_container)] + self._text_xpaths(["OK"])

    def share_button_xpaths(self) -> List[str]:
        """Final Share/Publish button.

        Text/content-desc come FIRST on purpose: the `share_button_container` spans the
        full footer width (Save draft + Share) and its center misses the actual button,
        while `content-desc="Share"` targets the real (right-half) button precisely. The
        resource-id selectors stay as fallbacks."""
        return self._text_xpaths(self.publish_texts) + [
            self._rid_xpath(self.share_footer_button),
            self._rid_xpath(self.share_button),
        ]

CONTENT_CREATION_SELECTORS = ContentCreationSelectors()
