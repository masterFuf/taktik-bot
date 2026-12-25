"""English (en) UI string overlay for Instagram selectors.

ONE module per language. Holds ONLY the language-specific selector fragments
(``@text`` / ``@content-desc`` / ``@hint`` / bare labels) keyed by
``"<surface>.<field>"``. Language-neutral selectors (resource-id / class /
position) live in the selector dataclasses under ``ui/selectors/**`` and are
combined with these via ``L(key)`` (see ``locales/__init__.py``).

Provenance: fragments extracted from the historical EN/FR selector lists
(real device dumps, Instagram v410.0.0.53.71).
"""
from typing import Dict, List

STRINGS: Dict[str, List[str]] = {
    # --- auth ---
    # The account sheet the profile's @username opens (410).
    "auth.account_switcher_sheet_indicators": [
        "//android.widget.Button[@content-desc=\"Add Instagram account\"]",
        "//android.widget.Button[@content-desc=\"Go to Accounts Center\"]",
    ],
    "auth.contacts_sync_popup": [
        "//*[contains(@text, \"Allow access to your contacts\")]",
        "//android.widget.Button[@content-desc=\"Allow\"]",
    ],
    "auth.create_account_button": [
        "//android.view.View[@content-desc=\"Create new account\"]",
        "//android.widget.Button[@content-desc=\"Create new account\"]",
        "//*[.//android.view.View[@content-desc=\"Create new account\"]]",
    ],
    "auth.error_message_selectors": [
        "//android.widget.TextView[contains(@text, \"incorrect\")]",
        "//android.widget.TextView[contains(@text, \"Incorrect\")]",
        "//android.widget.TextView[contains(@text, \"suspended\")]",
        "//android.widget.TextView[contains(@text, \"blocked\")]",
        "//android.widget.TextView[contains(@text, \"too many\")]",
        "//android.widget.TextView[contains(@text, \"Try again\")]",
    ],
    "auth.forgot_password_button": [
        "//android.widget.Button[@content-desc=\"Forgot password?\"]",
        "//android.widget.Button[.//android.view.View[@content-desc=\"Forgot password?\"]]",
    ],
    "auth.google_autofill_dismiss_button": [
        "//android.widget.ImageView[@content-desc=\"Cancel\"]",
    ],
    "auth.home_logged_out_screen_indicators": [
        "//android.widget.Button[@content-desc=\"Log into another account\"]",
        "//android.view.View[@content-desc=\"Create new account\"]",
        "//android.widget.ImageView[@content-desc=\"Instagram from Meta\"]",
    ],
    "auth.location_permission_dialog": [
        "//*[(contains(@text, \"Allow Instagram to access this device's location\") or contains(@text, \"Allow Instagram to access this device’s location\"))]",
    ],
    "auth.log_into_another_account_button": [
        "//android.widget.Button[@content-desc=\"Log into another account\"]",
        "//android.view.View[@content-desc=\"Log into another account\"]",
        "//*[contains(@content-desc, \"Log into another account\")]",
    ],
    "auth.login_button": [
        "//android.widget.Button[@content-desc=\"Log in\"]",
        "//android.widget.Button[.//android.view.View[@content-desc=\"Log in\"]]",
    ],
    "auth.login_screen_indicators": [
        "//android.widget.ImageView[@content-desc=\"Instagram from Meta\"]",
        "//android.widget.Button[contains(@content-desc, \"English\")]",
        "//android.widget.Button[@content-desc=\"Log in\"]",
    ],
    "auth.notification_popup": [
        "//android.widget.Button[contains(@text, \"Not Now\")]",
    ],
    "auth.password_field": [
        "//android.widget.EditText[contains(@content-desc, \"Password\")]",
    ],
    "auth.password_only_screen_indicators": [
        "//android.widget.Button[@content-desc=\"Forgot password?\"]",
    ],
    "auth.profile_selection_screen": [
        "//android.widget.Button[@content-desc=\"Use another profile\"]",
        "//*[contains(@text, \"Use another profile\")]",
    ],
    "auth.profile_tab_button": [
        "//android.widget.FrameLayout[@content-desc=\"Profile\"]",
    ],
    "auth.save_button_selectors": [
        "//android.widget.Button[@content-desc=\"Save\"]",
        "//android.widget.Button[.//android.view.View[@content-desc=\"Save\"]]",
    ],
    "auth.save_login_info_dialog_indicators": [
        "//android.widget.TextView[@resource-id=\"com.instagram.android:id/igds_headline_headline\" and @text=\"Save your login info?\"]",
    ],
    "auth.save_login_info_not_now_button": [],
    "auth.save_login_info_not_now_buttons": [],
    "auth.save_login_info_popup": [
        "//android.view.View[@content-desc=\"Save your login info?\"]",
        "//android.widget.TextView[@resource-id=\"com.instagram.android:id/igds_headline_headline\" and contains(@text, \"Save\")]",
    ],
    "auth.save_login_info_success_popup": [
        "//android.view.View[@content-desc=\"Save your login info?\"]",
        "//android.view.View[contains(@content-desc, \"Save your login info\")]",
        "//android.view.View[contains(@text, \"Save your login info\")]",
    ],
    "auth.signup_next_button": [
        "//android.widget.Button[@content-desc=\"Next\"]",
        "//android.view.View[@content-desc=\"Next\"]",
    ],
    "auth.two_factor_confirm_button": [
        "//android.widget.Button[contains(@text, \"Confirm\")]",
        "//android.widget.Button[contains(@text, \"Next\")]",
    ],
    "auth.two_factor_indicators": [
        "//android.widget.TextView[contains(@text, \"security code\")]",
        "//android.widget.TextView[contains(@text, \"verification\")]",
    ],
    "auth.use_another_profile_button": [
        "//android.widget.Button[@content-desc=\"Use another profile\"]",
        "//*[contains(@text, \"Use another profile\")]",
    ],
    "auth.username_clear_button": [
        "//android.widget.ImageView[@content-desc=\"Clear Username, email or mobile number text\"]",
        "//android.widget.ImageView[contains(@content-desc, \"Clear\") and contains(@content-desc, \"Username\")]",
    ],
    "auth.username_field": [
        "//android.widget.EditText[contains(@content-desc, \"Username, email or mobile number\")]",
    ],
    # --- button ---
    "button.comment_button": [
        "//*[contains(@content-desc, \"Comment\")]",
    ],
    "button.like_button": [
        "//*[contains(@content-desc, \"Like\")]",
    ],
    "button.save_button": [
        "//*[contains(@content-desc, \"Save\")]",
    ],
    # Bare LABELS of a post action bar's buttons (not xpaths). Post scraping identifies a
    # counter by the button PRECEDING it, and used to read that button with hardcoded
    # English, so shares and saves came back as zero in every other language. Compared
    # through `normalize_ui_label` (apostrophe shapes folded).
    "button.action_label_like": [
        "Like",
    ],
    "button.action_label_comment": [
        "Comment",
    ],
    "button.action_label_share": [
        "Send",
        "Share",
    ],
    "button.action_label_save": [
        "Save",
    ],
    "button.share_button": [
        "//*[contains(@content-desc, \"Share\")]",
    ],
    # --- content_creation ---
    "content_creation.caption_placeholder_texts": [
        "Write a caption...",
    ],
    "content_creation.create_button_texts": [
        "Create",
    ],
    "content_creation.edit_video_indicators": [
        "Edit video",
    ],
    "content_creation.location_button_texts": [
        "Add location",
    ],
    "content_creation.next_descriptions": [
        "Next",
    ],
    "content_creation.next_texts": [
        "Next",
    ],
    "content_creation.popup_button_texts": [
        "Got it",
        "Continue",
        "Not now",
        "Skip",
    ],
    "content_creation.post_type_texts": [
        "POST",
    ],
    "content_creation.publish_texts": [
        "Share",
    ],
    "content_creation.reel_draft_bodies": [
        "If you start a new video, this draft will be saved.",
    ],
    "content_creation.reel_draft_headlines": [
        "Keep editing your draft?",
    ],
    "content_creation.reel_draft_start_new_texts": [
        "Start new video",
    ],
    # A thumbnail selected in the gallery, followed by its page in the carousel.
    "content_creation.selected_media_descriptions": [
        "Selected media number",
    ],
    "content_creation.story_publish_texts": [
        "Share",
        "Your story",
    ],
    "content_creation.gallery_texts": [
        "Gallery",
    ],
    "content_creation.your_story_texts": [
        "Your story",
    ],
    "content_creation.add_to_story_texts": [
        "Add to story",
    ],
    # --- detection ---
    "detection.business_account_indicators": [
        # The "Contact" button of the header action row, and our own professional
        # dashboard entry. Exact labels, scoped: a bio or a name may say "Professional".
        "//*[contains(@resource-id, \"profile_header_actions_top_row\")]//*[@text=\"Contact\"]",
        "//*[@text=\"Professional dashboard\"]",
    ],
    "detection.carousel_selectors": [
        "//*[contains(@content-desc, \"likes\") and contains(@content-desc, \"comment\")]",
    ],
    "detection.end_of_list_indicators": [
        "//*[contains(@text, \"See all suggestions\")]",
        "//*[contains(@text, \"caught up\")]",
        "//*[contains(@text, \"No more suggestions\")]",
        "//*[contains(@text, \"End of list\")]",
        "//*[contains(@text, \"No more\")]",
        "//*[(contains(@text, \"That's all\") or contains(@text, \"That’s all\"))]",
    ],
    "detection.error_message_indicators": [
        "//*[contains(@text, \"Error\")]",
        "//*[contains(@text, \"Failed\")]",
        "//*[contains(@text, \"Retry\")]",
    ],
    "detection.followers_list_end_indicators": [
        "//*[@resource-id=\"com.instagram.android:id/row_text_textview\" and contains(@text, \"And \") and contains(@text, \" others\")]",
        "//*[contains(@text, \" others\") and @resource-id=\"com.instagram.android:id/row_text_textview\"]",
    ],
    "detection.hashtag_page_indicators": [
        "//*[contains(@text, \"posts\")]",
        "//*[contains(@text, \"Recent\")]",
        "//*[contains(@text, \"Top\")]",
    ],
    "detection.hashtag_search_bar_selectors": [
        "//android.widget.EditText[contains(@text, \"Search\")]",
    ],
    "detection.home_screen_indicators": [
        "//*[contains(@content-desc, \"Home\") and @selected=\"true\"]",
    ],
    # The whole content-desc of a post's like button when the post is liked, compared WHOLE. The one
    # list of these labels (`DETECTION_SELECTORS.liked_heart_labels`). « Liked » with its `selected`
    # true: Instagram 410, the fixture `ig410_en_likers_sheet_own_account_c57s.xml`.
    "detection.liked_heart_labels": [
        "Liked",
        "Unlike",
    ],
    "detection.likes_count_selectors": [
        "//*[contains(@content-desc, \"likes\")]",
        "//android.widget.TextView[contains(@text, \"likes\")]",
    ],
    "detection.limited_followers_indicators": [
        "//*[@resource-id=\"com.instagram.android:id/row_text_textview\" and contains(@text, \"We limit the number of followers\")]",
        "//*[contains(@text, \"We limit the number of followers shown\")]",
    ],
    "detection.load_more_selectors": [
        "//*[contains(@text, \"See more\")]",
        "//*[contains(@text, \"see more\")]",
        "//*[contains(@content-desc, \"See more\")]",
        "//*[contains(@text, \"Load more\")]",
        "//*[contains(@text, \"Show more\")]",
        "//*[@content-desc=\"Load more\"]",
        "//*[@content-desc=\"Show more\"]",
    ],
    "detection.loading_spinner_indicators": [
        "//*[contains(@content-desc, \"Loading\")]",
    ],
    "detection.login_required_indicators": [
        "//*[contains(@text, \"Log in\")]",
        "//*[contains(@text, \"Login\")]",
    ],
    "detection.own_profile_indicators": [
        "//*[@content-desc=\"Edit profile\"]",
        "//*[contains(@text, \"Edit profile\")]",
        "//*[contains(@text, \"Share profile\")]",
    ],
    "detection.post_error_indicators": [
        "//*[contains(@text, \"Sorry\")]",
        "//*[contains(@text, \"not found\")]",
        "//*[contains(@text, \"unavailable\")]",
        "//*[contains(@text, \"private\")]",
    ],
    "detection.private_account_indicators": [
        "//*[@resource-id=\"com.instagram.android:id/igds_headline_emphasized_headline\" and contains(@text, \"private\")]",
        "//*[@resource-id=\"com.instagram.android:id/row_profile_header_empty_profile_notice_title\" and @text=\"This account is private\"]",
        "//*[contains(@text, \"This account is private\")]",
        "//*[contains(@content-desc, \"This account is private\")]",
    ],
    "detection.profile_screen_indicators": [
        "//*[@content-desc=\"Edit profile\"]",
        "//*[contains(@text, \"Edit profile\")]",
        "//*[@resource-id=\"com.instagram.android:id/profile_header_follow_button\" and contains(@text, \"Follow\")]",
        "//*[@resource-id=\"com.instagram.android:id/profile_header_follow_button\" and contains(@text, \"Following\")]",
    ],
    "detection.rate_limit_indicators": [
        "//*[contains(@text, \"Too many requests\")]",
        "//*[contains(@text, \"Please wait\")]",
        "//*[contains(@text, \"Action blocked\")]",
    ],
    "detection.recent_tab_selectors": [
        "//android.widget.TextView[@text=\"Recent\"]",
        "//*[contains(@text, \"Recent\")]",
        "//android.widget.TextView[contains(@content-desc, \"Recent\")]",
    ],
    "detection.reel_indicators": [
        "//*[contains(@content-desc, \"Reel by\")]",
    ],
    "detection.search_bar_selectors": [
        "//android.widget.EditText[contains(@text, \"Search\")]",
    ],
    "detection.search_screen_indicators": [
        "//*[contains(@content-desc, \"Search\") and @selected=\"true\"]",
        "//android.widget.TextView[@package=\"com.instagram.android\" and contains(@text, \"Search\")]",
    ],
    "detection.suggestions_section_indicators": [
        "//*[contains(@text, \"See all suggestions\")]",
        "//*[contains(@text, \"Suggestions for you\")]",
        "//*[@resource-id=\"com.instagram.android:id/row_header_textview\" and contains(@text, \"Suggested for you\")]",
    ],
    "detection.verified_account_indicators": [
        # On the action bar title only (see DetectionSelectors).
        "//*[contains(@resource-id, \"action_bar_title\") and contains(@content-desc, \"Verified\")]",
    ],
    # --- direct_message ---
    "direct_message.conversation_back_description_contains": [],
    "direct_message.conversation_back_descriptions": [
        "Back",
    ],
    "direct_message.direct_tab_content_desc": [],
    "direct_message.direct_tab_content_descriptions": [],
    "direct_message.dm_inbox_description_contains": [],
    "direct_message.inbox_recommendation_texts": [
        "Suggested for you",
    ],
    "direct_message.inbox_top_visible_texts": [
        "Search or ask Meta AI",
        "Search",
    ],
    # PRESENCE prefixes: in a thread row the first content-desc segment is not always the
    # username — when the contact is online the row opens with their status instead. This
    # guard used to know only the English form, so other languages returned the STATUS as
    # the conversation name.
    "direct_message.presence_prefixes": [
        "Active",
        "Online",
    ],
    "direct_message.message_system_text_fragments": [
        # English twins of the fr-FR strings verified on device. Best-effort wording: only
        # the fr forms were observed live, so an unmatched en hint degrades to "one extra
        # line captured", never to a lost message.
        "double tap to",
        "add to your story",
        "swipe up",
        "mentioned you",
        "you invited",
    ],
    "direct_message.new_message_button": [],
    # The message-requests pill of an inbox laid out with pills (All / Primary / General /
    # Requests), read at the start of its content-desc ("Requests, 1 unread message"; the pill's
    # own text reads "cRequests"). 410, Lab corpus of 2026-09-30 (fixture ig410_en_dm_inbox.xml).
    "direct_message.requests_pill_labels": [
        "Requests",
    ],
    # The main conversations pill of the inbox (ig410_en_dm_inbox.xml, 410).
    "direct_message.primary_pill_labels": [
        "Primary",
    ],
    # The icon of a bubble of ours waiting to be sent, with no network (Pixel 6 Pro, 410, 2026-10-24).
    "direct_message.pending_send_descriptions": [
        "Sending…",
    ],
    "direct_message.outgoing_digest_prefixes": [],
    "direct_message.send_button_descriptions": [
        "Send",
        "Send message",
    ],
    # --- discover people (account suggestions) ---
    # Bare LABEL fragments (not xpaths): action-bar title of the suggestions screen.
    "discover_people.screen_title_texts": [
        "Discover people",
    ],
    # --- feed ---
    "feed.comment_button": [
        "//*[contains(@content-desc, \"Comment\")]",
    ],
    "feed.comment_input": [
        "//*[contains(@text, \"Add a comment\")]",
    ],
    "feed.comment_send_button": [
        "//*[contains(@content-desc, \"Post\")]",
        "//*[contains(@text, \"Post\")]",
    ],
    "feed.likes_count_button": [
        "//*[contains(@text, \"likes\")]",
    ],
    "feed.reel_indicators": [
        "//*[contains(@content-desc, \"Reel by\")]",
    ],
    # "Ad" is matched EXACTLY, never by containment: `contains(@text, "Ad")` also matches
    # "Add to story" — which sits in the feed's own story tray — plus every user called
    # Adam and the "Ads you might like" unit. On an English phone that marked a normal post
    # as sponsored and skipped it. The label itself is a standalone word, so equality is
    # both correct and sufficient; "Sponsored" is discriminating enough to keep as contains.
    "feed.sponsored_indicators": [
        "//*[contains(@text, \"Sponsored\")]",
        "//*[@text=\"Ad\"]",
    ],
    # --- hashtag ---
    "hashtag.hashtag_header": [
        "//*[contains(@text, \"posts\")]",
    ],
    # The reel viewer only. The same label names a home feed row (off, as in French), every grid
    # cell ("Reel by <display name> at row 1, column 2": profile, explore, hashtag grid; French
    # says "Reel par" there), the feed suggestions ("Suggested Reel by ...") and the view-count
    # preview of one's own reel: a display name or another screen's account (IG 410 dumps).
    "hashtag.reel_author_container": [
        "//*[starts-with(@content-desc, \"Reel by \")]"
        "[not(contains(@content-desc, \" at row \") or contains(@content-desc, \" at Row \")"
        " or contains(@content-desc, \"View Count\"))]"
        # Home = feed_tab selected, or its icon only (IG 410).
        "[not(//*[@resource-id=\"com.instagram.android:id/feed_tab\"][@selected=\"true\""
        " or .//*[@resource-id=\"com.instagram.android:id/tab_icon\" and @selected=\"true\"]])]",
    ],
    # Header of the suggestions zone at the BOTTOM of the notifications screen. Raw
    # labels, not xpaths: the fields of that surface carry no resource-id, so the text
    # seul point d'ancrage possible.
    "notifications.suggestions_header_texts": [
        "Suggestions",
        "Suggested for you",
    ],
    # --- navigation ---
    # Tabs and back arrows: Instagram's own nodes only. Every dump also holds the Android
    # navigation bar (com.android.systemui:id/back "Back", :id/home_button "Home") and can hold
    # the launcher (accessibility_action_view "Home"): a tap there leaves Instagram.
    # A clone's package is swapped in by the clone proxy.
    "navigation.back_button": [
        "//*[contains(@content-desc, \"Back\") and @package=\"com.instagram.android\"]",
    ],
    "navigation.back_buttons": [
        "//android.widget.ImageView[@content-desc=\"Back\" and @package=\"com.instagram.android\"]",
        "//*[@content-desc=\"Back\" and @package=\"com.instagram.android\"]",
    ],
    "navigation.close_button": [
        "//*[contains(@content-desc, \"Close\")]",
        "//*[contains(@content-desc, \"Cancel\")]",
    ],
    "navigation.explore_search_bar": [
        "//android.widget.TextView[contains(@text, \"Search\")]",
        "//android.widget.EditText[contains(@hint, \"Search\")]",
        "//*[contains(@content-desc, \"Search\")]",
    ],
    "navigation.home_tab": [
        # Inside Instagram's tab bar only. Outside it, "Home" is the Android navigation bar's
        # home button, a launcher's home screen, and Instagram's own "Back to Home" camera
        # buttons and any name holding the word (a "Follow ... Home & Office" button).
        # The proxy makes the tab_bar id match any package's, hence @package too.
        "//*[@resource-id=\"com.instagram.android:id/tab_bar\"]//*[contains(@content-desc, \"Home\") and @package=\"com.instagram.android\"]",
    ],
    "navigation.profile_tab": [
        # Inside Instagram's tab bar only: outside it, "Profile" is every avatar's "Profile
        # picture of ..." (feed, follow lists, another profile's header, a story).
        # The proxy makes the tab_bar id match any package's, hence @package too.
        "//*[@resource-id=\"com.instagram.android:id/tab_bar\"]//*[contains(@content-desc, \"Profile\") and @package=\"com.instagram.android\"]",
    ],
    "navigation.recent_tab_selectors": [
        "//*[contains(@text, \"Recent\")]",
        "//*[contains(@content-desc, \"Recent\")]",
    ],
    "navigation.search_tab": [
        # Inside Instagram's tab bar only: outside it, "Search" is a launcher's search bar and
        # Instagram's own search fields (search_bar_glyph, search_edit_text).
        # The proxy makes the tab_bar id match any package's, hence @package too.
        "//*[@resource-id=\"com.instagram.android:id/tab_bar\"]//*[contains(@content-desc, \"Search\") and @package=\"com.instagram.android\"]",
    ],
    "navigation.top_tab_selectors": [
        "//*[contains(@text, \"Top\")]",
        "//*[contains(@content-desc, \"Top\")]",
    ],
    # --- notification ---
    "notification.activity_entry": [
        "//*[contains(@content-desc, \"Notifications\")]",
    ],
    "notification.notifications_screen_indicators": [
        "//*[@resource-id=\"com.instagram.android:id/action_bar_title\" and @text=\"Notifications\"]",
    ],
    "notification.activity_screen_indicators": [
        "//*[contains(@text, \"Activity\")]",
    ],
    "notification.filter_button": [
        "//*[@resource-id=\"com.instagram.android:id/action_bar_button_action\" and @content-desc=\"Filter\"]",
        "//*[contains(@content-desc, \"Filter\")]",
        "//*[contains(@text, \"Filter\")]",
    ],
    "notification.inline_follow_request_text": [
        "//android.widget.TextView[contains(@text, \"requested to follow you\")]",
        "//android.widget.TextView[contains(@text, \"wants to follow you\")]",
    ],
    "notification.inline_confirm_button": [
        "//*[@resource-id=\"com.instagram.android:id/igds_button\" and @text=\"Confirm\"]",
        "//*[@resource-id=\"com.instagram.android:id/igds_button\" and contains(@text, \"Confirm\")]",
    ],
    "notification.inline_dismiss_button": [
        "//android.widget.ImageView[@content-desc=\"Dismiss\"]",
        "//*[contains(@content-desc, \"Dismiss\")]",
    ],
    "notification.follow_requests_header": [
        "//*[contains(@resource-id, \"activity_feed_newsfeed_story_row\")][.//*[contains(@text, \"Follow requests\")]]",
        "//*[contains(@text, \"Follow requests\")]",
    ],
    # Raw text of the grouped follow-requests digest row (NOT an xpath) — used to
    # drop that digest row from the classified feed since requests are surfaced apart.
    "notification.follow_requests_digest": [
        "Follow requests",
    ],
    # Raw text of the ads activity entry at the top of the feed (NOT an xpath). The 410 capture
    # (ig410_en_notifications_filter_sheet) keeps only these two words readable.
    "notification.ads_activity_entry": [
        "Recent activity",
    ],
    # "Show more" button that loads older notifications (exact text to avoid the
    # inline "… more" comment expander).
    "notification.show_more": [
        "//*[@text=\"Show more\"]",
    ],
    # Header that marks the END of the pending follow-requests list on the
    # sub-screen (everything below is recommendations, not requests).
    "notification.suggested_for_you": [
        "//*[contains(@text, \"Suggested for you\")]",
    ],
    "notification.follow_requests_section": [
        "//*[contains(@text, \"Follow requests\")]",
    ],
    "notification.comment_mention_text": [
        "//android.widget.TextView[contains(@text, \"mentioned you in a comment\")]",
    ],
    "notification.reply_button": [
        "//android.widget.Button[@text=\"Reply\"]",
        "//*[contains(@text, \"Reply\")]",
    ],
    # Inline "Like button" affordance on a comment / mention row (content-desc,
    # NOT an xpath — matched by EXACT equality against a node's content-desc so the
    # already-liked state "Unlike button" never matches and re-unlikes).
    "notification.inline_like_button": [
        "Like button",
    ],
    # Inline "Reply" affordance LABEL on a comment / mention row (plain text, NOT an
    # xpath — matched by EXACT text equality to pair the Reply Button with its row by
    # bounds, then tapped to open the comment thread focused on that comment).
    "notification.reply_label": [
        "Reply",
    ],
    # Inline "Follow back" LABEL on a "started following you" row (plain text, NOT an
    # xpath — the igds_button container is empty, the label lives on a child TextView;
    # matched by EXACT text equality so the already-followed "Following" state never
    # matches and a follow is never undone). From dump navigation.go_notifications
    # 2026-06-19 (EN, IG 410.0.0.53.71).
    "notification.inline_follow_back_button": [
        "Follow back",
    ],
    # Inline truncation-expander WORD ("… more"). A ClickableSpan with no node, so it is
    # located by OCR on the row crop (not an xpath) and tapped to reveal the full comment.
    "notification.expander_words": [
        "more",
    ],
    "notification.comment_like_text": [
        "//android.widget.TextView[contains(@text, \"liked your comment\")]",
    ],
    "notification.message_row_text": [
        "//android.widget.TextView[contains(@text, \"You have a message from\")]",
    ],
    "notification.notification_action_text": [
        "//android.widget.TextView[contains(@text, \"liked\")]",
        "//android.widget.TextView[contains(@text, \"started following\")]",
        "//android.widget.TextView[contains(@text, \"commented\")]",
    ],
    "notification.notification_username": [
        "//android.widget.TextView[contains(@text, \"@\")]",
    ],
    "notification.follow_requests_screen_indicators": [
        "//*[@resource-id=\"com.instagram.android:id/action_bar_title\" and @text=\"Discover people\"]",
    ],
    "notification.request_accept_button": [
        "//*[@resource-id=\"com.instagram.android:id/row_requested_user_accept_secondary\" and @text=\"Confirm\"]",
        "//*[@resource-id=\"com.instagram.android:id/row_requested_user_accept_secondary\" and contains(@text, \"Confirm\")]",
    ],
    "notification.request_ignore_button": [
        "//*[@resource-id=\"com.instagram.android:id/row_requested_user_ignore\" and @text=\"Remove\"]",
        "//*[@resource-id=\"com.instagram.android:id/row_requested_user_ignore\" and contains(@text, \"Remove\")]",
    ],
    "notification.see_all_header": [
        "//*[@resource-id=\"com.instagram.android:id/row_header_action\" and contains(@text, \"See all\")]",
        "//*[contains(@text, \"See all\")]",
    ],
    # --- notification classifier text fragments (plain substrings, matched
    # case-insensitively via `contains` against an activity-feed row's text).
    # NOT XPath: these are the localized phrases that identify the row TYPE.
    # EN strings are confirmed from real device dumps. ---
    "notification.type_comment_mention": [
        "mentioned you in a comment",
    ],
    "notification.type_comment_reply": [
        "replied to your comment",
    ],
    "notification.type_comment_like": [
        "liked your comment",
    ],
    "notification.type_post_comment": [
        "commented on your post",
        "commented on your photo",
        "commented on your video",
        "commented",
    ],
    "notification.type_post_like": [
        "liked your photo",
        "liked your post",
        "liked your video",
        "liked your reel",
    ],
    "notification.type_new_follower": [
        "started following you",
    ],
    "notification.type_follow_request": [
        "requested to follow you",
        "wants to follow you",
    ],
    "notification.type_message": [
        "you have a message from",
        "message from",
    ],
    "notification.type_shared": [
        "shared a photo",
        "published a thread",
        "shared a post",
        "shared",
    ],
    # --- popup ---
    "popup.automation_popup_indicators": [
        "//android.widget.TextView[@text='Likes']",
        "//android.widget.TextView[@text='Like']",
        "//android.widget.EditText[contains(@text, 'Search')]",
        "//android.widget.ImageView[@content-desc='Close']",
        "//android.widget.Button[@text='Follow']",
    ],
    "popup.automation_user_selectors": [
        "//android.widget.LinearLayout[.//android.widget.TextView and .//android.widget.Button[@text='Follow']]",
        "//android.view.ViewGroup[.//android.widget.TextView and .//android.widget.Button[@text='Follow']]",
    ],
    "popup.close_popup_selectors": [
        "//android.widget.ImageView[@content-desc='Close']",
        "//android.widget.Button[@content-desc='Close']",
    ],
    "popup.comments_view_indicators": [
        "//*[@text=\"Comments\"]",
        "//*[contains(@text, \"What do you think\")]",
        "//*[contains(@text, \"Add a comment\")]",
        "//*[contains(@hint, \"Add a comment\")]",
        "//*[contains(@hint, \"What do you think\")]",
    ],
    # Bare LABEL fragments (not xpaths): proof that the igds alert on screen is the
    # contacts-access request and not another alert wearing the same resource-ids.
    "popup.contacts_access_headline_texts": [
        "access your contacts",
        "sync contacts",
    ],
    # Bare LABEL fragments: the questions of Android's permission prompt that the check of pages
    # grants (any other, contacts or location, is refused by Back). Android's wording, none
    # captured in English yet (the French ones are, on Android 12).
    "popup.permission_prompt_granted_questions": [
        "take pictures",
        "record audio",
        "access photos",
        "send you notifications",
    ],
    # "popup.account_challenge_texts": to capture. The English account check (challenge screen)
    # was never read on a phone, so no headline is written here; its activity proves it in every
    # language (`ProblematicPageSelectors.account_challenge_activities`).
    "popup.follow_suggestions_close_methods": [
        "//*[contains(@content-desc, \"Close\")]",
        "//*[contains(@content-desc, \"Dismiss\")]",
    ],
    "popup.follow_suggestions_indicators": [
        "//android.widget.TextView[contains(@text, \"Suggested for you\")]",
    ],
    "popup.likers_popup_indicators": [],
    "popup.not_now_selectors": [
        "//android.widget.Button[contains(@text, \"Not Now\")]",
        "//android.widget.TextView[contains(@text, \"Not Now\")]",
        # Instagram's map card (English capture, April 2026, version not recorded): « Not now », lower
        # case, on its secondary action, the label in content-desc.
        "//*[contains(@resource-id, \"igds_headline_secondary_action_text_button\")][@content-desc=\"Not now\"]",
    ],
    # Bare LABEL: the area above a bottom sheet, which closes it (IG 410, video editor).
    "popup.sheet_close_labels": [
        "Close sheet",
    ],
    "popup.review_account_cancel_button": [
        "//android.widget.Button[@text=\"Cancel\"]",
        "//android.widget.TextView[@text=\"Cancel\"]",
    ],
    "popup.review_account_follow_button": [
        "//android.widget.Button[@text=\"Follow\"]",
        "//android.widget.Button[contains(@text, \"Follow\") and not(contains(@text, \"Following\"))]",
    ],
    "popup.review_account_popup_indicators": [
        "//android.widget.TextView[contains(@text, \"Review this account\")]",
        "//android.widget.TextView[contains(@text, \"before following\")]",
        "//android.widget.TextView[contains(@text, \"Date joined\")]",
        "//android.widget.TextView[contains(@text, \"Account based in\")]",
    ],
    "popup.unfollow_confirmation_selectors": [
        "//*[contains(@text, \"Unfollow\")]",
        "//*[contains(@text, \"Confirm\")]",
    ],
    # --- post ---
    "post.automation_like_count_selectors": [
        "//android.view.ViewGroup[@content-desc='Like']/following-sibling::android.widget.Button[1]",
        "//android.widget.TextView[contains(@text, 'like') and not(contains(@text, 'comment'))]",
    ],
    "post.automation_like_indicators": [
        "//android.view.ViewGroup[@content-desc='Like']/following-sibling::android.widget.Button[contains(@text, '1') or contains(@text, '2') or contains(@text, '3') or contains(@text, '4') or contains(@text, '5') or contains(@text, '6') or contains(@text, '7') or contains(@text, '8') or contains(@text, '9')]",
    ],
    "post.automation_reel_specific_indicators": [
        "//android.widget.Button[@content-desc='Like this reel']",
        "//android.widget.Button[@content-desc='Share this reel']",
        "//android.widget.TextView[contains(@text, 'Original audio')]",
    ],
    "post.back_button_selectors": [
        "//android.widget.ImageView[@content-desc=\"Back\"]",
        "//*[@content-desc=\"Back\"]",
    ],
    "post.classic_post_indicators": [
        "//android.widget.TextView[contains(@text, 'View all') and contains(@text, 'comment')]",
        "//android.widget.Button[@content-desc='Comment']",
    ],
    "post.comment_button_indicators": [
        "//android.widget.Button[contains(@content-desc, 'Comment')]",
    ],
    "post.comment_button_selectors": [
        "//*[contains(@content-desc, \"Comment\") and @clickable=\"true\"]",
        "//android.widget.ImageView[contains(@content-desc, \"Comment\")]",
    ],
    # IG 410 hints the comments sheet composer "What do you think of this?".
    "post.comment_field_selectors": [
        "//*[contains(@hint, \"Add a comment\")]",
        "//*[contains(@hint, \"What do you think\")]",
    ],
    "post.comments_view_indicators": [
        "//*[contains(@text, \"Comments\")]",
        "//*[contains(@content-desc, \"Add a comment\")]",
    ],
    "post.copy_link_description_labels": [
        "Copy link",
    ],
    "post.copy_link_labels": [
        "Copy link",
        "Copy Link",
    ],
    "post.like_button_advanced_selectors": [
        "//*[contains(@content-desc, \"Like\")][@clickable=\"true\"]",
    ],
    # Exact label: a containment would also take the "Like button" of a notification row and
    # the "Like Story" of the story viewer. Feed/post Button, reel ImageView (IG 410).
    "post.like_button_indicators": [
        "//android.widget.Button[@content-desc='Like']",
        "//android.widget.ImageView[@content-desc='Like']",
    ],
    # The reel counter reads "Like number is648. View likes" (IG 410); the comment counter
    # says "Comment number is...", the like button just "Like".
    "post.like_count_selectors": [
        "//*[contains(@content-desc, \"Like number is\")]",
    ],
    "post.liked_by_selectors": [
        "//*[starts-with(@text, \"Liked by\")]",
    ],
    "post.likes_count_click_selectors": [
        "//*[contains(@text, \"likes\")]",
    ],
    "post.photo_comment_selectors": [
        "//*[@resource-id=\"com.instagram.android:id/row_feed_photo_imageview\" and contains(@content-desc, \"comment\")]",
        "//*[contains(@content-desc, \"likes\") and contains(@content-desc, \"comment\")]",
    ],
    "post.photo_like_selectors": [
        "//*[@resource-id=\"com.instagram.android:id/row_feed_photo_imageview\" and contains(@content-desc, \"likes\")]",
        "//*[contains(@content-desc, \"likes\") and contains(@content-desc, \"comment\")]",
    ],
    "post.post_comment_button_selectors": [
        "//*[@text=\"Post\" and @clickable=\"true\"]",
        "//*[contains(@content-desc, \"Post\") and @clickable=\"true\"]",
    ],
    "post.post_detail_indicators": [
        "//*[@content-desc=\"Like\"]",
        "//*[@content-desc=\"Comment\"]",
    ],
    "post.post_elements": [
        "//android.widget.Button[@content-desc='Like']",
        "//android.widget.Button[@content-desc='Comment']",
    ],
    "post.post_view_indicators": [
        "//*[contains(@content-desc, \"Like\")]",
        "//*[contains(@content-desc, \"Comment\")]",
    ],
    "post.reel_author_username_selectors": [
        "//*[contains(@content-desc, \"Profile picture of\")]/..//android.widget.Button[@text]",
    ],
    "post.reel_indicators": [
        "//*[contains(@content-desc, \"Reel by\")]",
    ],
    "post.reel_like_selectors": [
        "//android.widget.TextView[contains(@text, \"likes\")]",
    ],
    "post.reel_player_indicators": [
        "//*[contains(@content-desc, \"Turn sound on\")]",
        "//*[contains(@content-desc, \"Turn sound off\")]",
    ],
    "post.save_button_selectors": [
        "//android.widget.ImageView[contains(@content-desc, \"Save\")]",
    ],
    "post.send_post_button_selectors": [
        "//*[contains(@content-desc, \"Post\")]",
        "//*[contains(@text, \"Post\")]",
        "//*[contains(@content-desc, \"Share\")]",
        "//*[contains(@text, \"Share\")]",
    ],
    "post.share_button_selectors": [
        "//*[@content-desc=\"Send Post\"]",
        "//android.widget.ImageView[contains(@content-desc, \"Share\")]",
    ],
    # "2 hours ago", "1 day ago", "3 days ago  •  See translation" under a post (IG 410). The
    # "ago" keeps song titles out ("Sunday Morning" of a music sticker).
    "post.timestamp_selectors": [
        "//android.widget.TextView[contains(@content-desc, \"hour\") and contains(@content-desc, \" ago\")]",
        "//android.widget.TextView[contains(@content-desc, \"day\") and contains(@content-desc, \" ago\")]",
    ],
    "post.username_extraction_selectors": [],
    "post.video_controls": [
        "//android.widget.Button[@content-desc='Play']",
        "//android.widget.Button[@content-desc='Pause']",
    ],
    "post.video_player_selectors": [
        "//android.widget.ImageView[contains(@content-desc, \"video\")]",
    ],
    # --- post_comments ---
    "post_comments.comment_composer_indicators": [
        "//*[contains(@hint, \"Add a comment\")]",
        "//*[contains(@hint, \"What do you think\")]",
    ],
    # Heart control on a comment row, NOT-liked state (plain text, NOT an xpath — matched
    # by CONTAINMENT against the node's content-desc, which reads either "Tap to like
    # comment" on a comment with no likes yet, or "<N> likes. Double tap to like comment
    # and press and hold to see all likes". Both share the fragment below).
    # IG 442 prefixes the comment body with "<handle> said ". Stripped when reading.
    # IG 442 rebuilt the feed suggestions carousel in Compose: no resource-id survives, so
    # the header/CTA pair is the only handle left. Paired on one row, never alone.
    # The carousel's labels come from the server, not from the app's language. On 410, 31
    # carousels of French apps read "Suggested for you" / "See all", and an English app
    # (Pixel 3a) showed "Suggestions pour vous" / "Voir tout". Both languages on both sides.
    "feed_suggestions.carousel_title_texts": [
        "Suggested for you",
        "Suggestions for you",
        "Suggestions pour vous",
    ],
    "feed_suggestions.carousel_cta_texts": [
        "See all",
        "See All",
        "Voir tout",
    ],
    "post_comments.comment_empty_state_texts": [
        "No comments",
    ],
    "post_comments.comment_said_connectors": [
        "said",
    ],
    "post_comments.comment_like_button": [
        "to like comment",
        # Mirror of the French rework measured on 442, where the article appears once the
        # comment already carries likes. NOT read on an English device -- harmless if wrong,
        # since an unmatched control is simply left alone.
        "to like a comment",
    ],
    # Same control, ALREADY-liked state. Tested FIRST and wins, so a liked comment is never
    # tapped again (which would unlike it).
    "post_comments.comment_unlike_button": [
        "to unlike comment",
        "to unlike a comment",
    ],
    # --- post_grid ---
    "post_grid.back_button_selectors": [
        "//android.widget.ImageView[@content-desc=\"Back\"]",
        "//*[@content-desc=\"Back\"]",
    ],
    # --- profile ---
    "profile.about_account_based_in_value": [
        "//*[contains(@content-desc, \"Account based in\")]/android.view.View[2]",
    ],
    "profile.about_account_date_joined_value": [
        "//*[contains(@content-desc, \"Date joined\")]/android.view.View[2]",
    ],
    "profile.about_account_page_indicators": [
        "//*[@resource-id=\"com.instagram.android:id/action_bar_title\" and @text=\"About this account\"]",
    ],
    "profile.advanced_follow_selectors": [
        "//android.widget.Button[@text=\"Follow\" and not(contains(@content-desc, \"followers\")) and not(contains(@content-desc, \"following\"))]",
        "//android.widget.Button[contains(@content-desc, \"Follow\") and not(contains(@content-desc, \"followers\"))]",
    ],
    "profile.follow_button": [
        "//*[contains(@text, \"Follow\") and not(contains(@text, \"Following\"))]",
    ],
    "profile.follow_button_text_labels": [
        "Follow",
    ],
    # STATE labels of the profile-header action button (resource-id
    # profile_header_follow_button). Raw LABELS, not xpaths: the read does a single device call
    # (the button is already resource-id scoped) then compares its text.
    # NOTE: the test order is load-bearing in the caller (following > requested > follow_back >
    # follow) because "Following" contains "Follow" and "Follow back" contains "Follow".
    # Tested BEFORE every other family: the unfollow label CONTAINS the follow one in
    # both languages. Without this family the unfollow button read as a follow button —
    # harmless on the profile header, where the resource-id scopes it, but not on a list
    # row, where it would have been tapped.
    "profile.follow_state_labels_unfollow": [
        "Unfollow",
    ],
    "profile.follow_state_labels_following": [
        "Following",
    ],
    "profile.follow_state_labels_requested": [
        "Requested",
    ],
    "profile.follow_state_labels_follow_back": [
        "Follow back",
    ],
    "profile.follow_state_labels_follow": [
        "Follow",
    ],
    "profile.followers_link": [
        "//*[contains(@content-desc, \"followers\")]",
        "//*[contains(@content-desc, \"Followers\")]",
        "//android.view.ViewGroup[.//android.widget.TextView[contains(@text, \"followers\")]]",
        "//android.widget.LinearLayout[.//android.widget.TextView[contains(@text, \"followers\")]]",
        "//android.widget.TextView[contains(@text, \"followers\")]",
        "//android.widget.TextView[contains(@text, \"Followers\")]",
    ],
    # SCOPE: a bare text match also caught profile_header_follow_context_text
    # ("Followed by X, Y" = mutual friends), a NON-clickable TextView above the button -> a
    # tap on this selector could land on that label. Scope by resource-id first, then fall back to
    # the Button class (the decoy is a TextView).
    "profile.following_button": [
        "//*[@resource-id=\"com.instagram.android:id/profile_header_follow_button\" and contains(@text, \"Following\")]",
        "//*[@resource-id=\"com.instagram.android:id/follow_button\" and contains(@text, \"Following\")]",
        "//android.widget.Button[contains(@text, \"Following\")]",
    ],
    "profile.following_link": [
        "//*[contains(@content-desc, \"following\")]",
        "//*[contains(@content-desc, \"Following\")]",
        "//android.view.ViewGroup[.//android.widget.TextView[contains(@text, \"following\")]]",
        "//android.widget.LinearLayout[.//android.widget.TextView[contains(@text, \"following\")]]",
        "//android.widget.TextView[contains(@text, \"following\")]",
        "//android.widget.TextView[contains(@text, \"Following\")]",
    ],
    "profile.message_button": [],
    "profile.message_button_text_labels": [],
    "profile.private_indicators": [
        "//*[contains(@text, \"Private\")]",
        "//*[contains(@text, \"private\")]",
        "//*[contains(@text, \"Follow to see\")]",
        "//*[contains(@content-desc, \"Private\")]",
    ],
    "profile.private_text_contains": [
        "account is private",
    ],
    # Bio truncation-expander word (plain text for OCR matching, NOT an xpath).
    "profile.bio_more_words": [
        "more",
    ],
    "profile.zero_posts_indicators": [],
    # --- scroll ---
    "scroll.end_of_list_indicators": [
        "//*[contains(@text, \"See all suggestions\")]",
        "//*[contains(@text, \"caught up\")]",
        "//*[contains(@text, \"No more suggestions\")]",
        "//*[contains(@text, \"End of list\")]",
        "//*[contains(@text, \"No more\")]",
        "//*[(contains(@text, \"That's all\") or contains(@text, \"That’s all\"))]",
    ],
    "scroll.load_more_selectors": [
        "//*[contains(@text, \"See more\")]",
        "//*[contains(@text, \"see more\")]",
        "//*[contains(@content-desc, \"See more\")]",
        "//*[contains(@text, \"Load more\")]",
        "//*[contains(@text, \"Show more\")]",
        "//*[@content-desc=\"Load more\"]",
        "//*[@content-desc=\"Show more\"]",
    ],
    # --- settings (Settings and activity -> Language and translations) ---
    "settings.language_and_translations_row": [
        "//*[@text=\"Language and translations\"]",
        "//*[contains(@text, \"Language and translations\")]",
    ],
    "settings.set_language_row": [
        "//*[@resource-id=\"com.instagram.android:id/row_simple_text_title\" and @text=\"Set language\"]",
        "//*[@text=\"Set language\"]",
    ],
    # --- text_input ---
    "text_input.bio_field_selectors": [
        "//*[contains(@hint, \"Bio\")]",
    ],
    "text_input.caption_field_selectors": [
        "//*[contains(@hint, \"Write a caption\")]",
    ],
    "text_input.comment_field_selectors": [
        "//*[contains(@hint, \"Add a comment\")]",
        "//*[contains(@hint, \"What do you think\")]",
    ],
    "text_input.send_button_selectors": [
        "//*[contains(@content-desc, \"Send\")]",
    ],
    # --- unfollow ---
    # Title of the followers tab of the unified follow-list view ("673 followers").
    "unfollow.followers_tab_labels": [
        "followers",
        "Followers",
    ],
    # The tab of OUR FOLLOWING in the unified list: "48 following" (Instagram 410, 2026-09).
    "unfollow.following_tab_labels": [
        "following",
        "Following",
    ],
    # The FANS category of the followers tab: people who follow you, whom you do not follow.
    "unfollow.fans_category_labels": [
        "don't follow back",
        "People you don",
    ],
    # The OTHER categories of the followers tab, those that are not the fans: read on Instagram 410
    # (Pixel 3a, 2026-09, the three categories served together).
    "unfollow.other_follower_category_labels": [
        "Least interacted with",
        "Deactivated accounts",
    ],
    # The words after the count of the line under a category's title: "user_2 and 276 others"
    # (Instagram 410, Pixel 3a, 2026-09). The singular ("and 1 other") was never seen in a dump.
    "unfollow.category_others_labels": [
        "others",
    ],
    "unfollow.follow_button_after_unfollow": [
        "//*[contains(@text, \"Follow\") and not(contains(@text, \"Following\"))]",
    ],
    "unfollow.following_button": [
        "//*[contains(@text, \"Following\")]",
        "//*[@resource-id=\"com.instagram.android:id/profile_header_follow_button\" and contains(@text, \"Following\")]",
    ],
    "unfollow.sort_button": [
        "//*[@content-desc=\"Sort by\"]",
    ],
    "unfollow.sort_option_default": [
        "//*[@resource-id=\"com.instagram.android:id/follow_list_sorting_option\"][@text=\"Default\"]",
    ],
    "unfollow.sort_option_earliest": [
        "//*[@resource-id=\"com.instagram.android:id/follow_list_sorting_option\"][@text=\"Date followed: Earliest\"]",
    ],
    "unfollow.sort_option_latest": [
        "//*[@resource-id=\"com.instagram.android:id/follow_list_sorting_option\"][@text=\"Date followed: Latest\"]",
    ],
    "unfollow.unfollow_confirm": [
        "//*[contains(@text, \"Unfollow\")]",
        "//android.widget.Button[contains(@text, \"Unfollow\")]",
    ],
    # --- text ---
    # Bare labels that a username extractor can pick up by mistake when it reads the
    # wrong node: the row shows "Follow" or "Like", not a handle. Compared through
    # `normalize_ui_label` (apostrophe shapes folded).
    "text.not_a_username": [
        "Like",
        "Likes",
        "Unlike",
        "Comment",
        "Comments",
        "Views",
        "Follow",
        "Following",
        "Followers",
        "Share",
    ],
    # --- watchdog ---
    "watchdog.ok_button_texts": [
        "Dismiss",
    ],
}
