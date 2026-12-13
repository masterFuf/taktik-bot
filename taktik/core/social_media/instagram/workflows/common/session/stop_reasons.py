"""The single vocabulary for "why did this Instagram session end".

Every terminal path used to invent its own answer. Two conventions had grown side by side --
formatted English sentences ("Follows limit reached (5/5)") and bare snake_case codes
("no_valid_post") -- and the desktop app recovered the meaning by running regular expressions
over the sentences. Any motive nobody had thought to match reached the operator as raw English,
and a motive nobody had thought to SET reached them as a completed run.

This module is the one place a stop motive is built. Each factory returns a `StopReason`
carrying three things:

- ``code``     the stable identifier the desktop app translates. This is the real payload.
- ``params``   the numbers the translated sentence needs, never pre-formatted into the text.
- ``text``     the English sentence, kept BYTE-FOR-BYTE identical to what each path emits today.

That last point is the whole safety argument of this change. As long as `text` reproduces the
current output exactly, routing every caller through this catalogue cannot alter what a run
reports -- which is verifiable by comparison rather than by replaying sessions on a device.
`text` is transitional: it disappears once no consumer reads it, and `code` remains.

Some codes deliberately differ from their legacy text (``posts_cap`` emits ``budget_reached``,
``list_unavailable`` emits ``followers_list_unavailable``). The code is the vocabulary we want;
the text is the legacy we must not disturb yet.

SCOPE -- this catalogue answers ONLY "why did the session end". Three neighbouring notions keep
their own vocabularies and must not be merged into it: why a PROFILE was rejected
(``filtered_profiles.reason``, which feeds the funnel analytics), the outcome of a sub-pass
(``feed/suggestions``, diagnostic only, never surfaced), and the process lifecycle
(STOPPED / INTERRUPTED, owned by the desktop side).

The terminal STATUS is now DERIVED from the family (see ``terminal_status``). It used to be the
caller's decision, and every caller decided the same thing: ``COMPLETED``, whatever had happened.
Measured on 25 consecutive runs, 23 were filed COMPLETED — including five that ended on
``navigation_lost`` and one that never managed to open the followers list and stopped after 44
seconds with zero interactions. The motive was right there in the log; the status contradicted it,
so the operator had no way to tell a finished run from a failed one.
"""


from typing import Any, Dict, Optional


#: Does the operator need to go and look? That is the only question the family answers, and the
#: reason there are three of them rather than the five this started with: on five, three names
#: made the developer reading them guess something else. The precise motive is always in `code`.
FAMILY_OK = "ok"          # stopped as expected -- nothing to do
FAMILY_FAILED = "failed"  # did not run -- go look
FAMILY_MANUAL = "manual"  # someone pressed stop


#: Terminal status of a session, derived from the reason's family. `failed` is the only family
#: that means "this did not run" — `ok` covers every legitimate end (limits reached, sources
#: exhausted, list finished) and `manual` is the operator's own stop, which the caller already
#: reports as STOPPED.
STATUS_COMPLETED = "COMPLETED"
STATUS_INTERRUPTED = "INTERRUPTED"


#: Motives that describe ONE source, not the session. A run over several targets splits its
#: budget between them; when a list runs dry that says nothing about the targets still waiting,
#: so the driver must hand over instead of cancelling what they were allotted. Everything else
#: — the duration, the global caps, a lost navigation — ends the session wherever it happens.
#:
#: Measured before this existed: a two-target run whose first list repeated itself stopped after
#: 25 minutes with the second target never opened, and filed itself COMPLETED.
_SOURCE_SCOPED_CODES = frozenset({
    "end_of_list",
    "end_of_list_repeated",
    "end_of_list_suggestions",
    "no_new_profiles",
    "known_streak",
    "scroll_streak",
    "scroll_budget",
})


def ends_the_session(reason: Any) -> bool:
    """Does this motive stop the whole run, or only the source it came from?

    An empty motive ends nothing: a source stops without one when it worked the quota it was
    given, or when a post link was worked with nothing to report, and the driver hands the budget
    left to the next source. An unknown motive ends the session: a driver that cannot place a
    motive must not keep spending budget on a run it no longer understands.
    """
    if not reason:
        return False
    code = getattr(reason, "code", None) or str(reason).strip().lower()
    return code not in _SOURCE_SCOPED_CODES


def terminal_status(reason: Any, default: str = STATUS_COMPLETED) -> str:
    """The status a run ending on `reason` deserves.

    Accepts a `StopReason` (which carries its family) or the bare legacy string a few call sites
    still pass. An unknown string keeps `default`: a motive nobody declared must not silently
    reclassify a run as failed — the mistake would be the same one this function fixes, in the
    other direction.
    """
    family = getattr(reason, "family", None)
    if family is None:
        family = _FAMILY_BY_CODE.get(str(reason or "").strip().lower())
    return STATUS_INTERRUPTED if family == FAMILY_FAILED else default


class StopReason(str):
    """One reason a session ended. Built only by the factories below.

    It IS the legacy English sentence -- ``str(reason)``, ``f"{reason}"`` and
    ``reason == "Follows limit reached (5/5)"`` all behave exactly as they did when this was a
    plain string. That is deliberate: the motive is passed from hand to hand through eight
    callers before reaching the terminal path, and making it a separate type would have meant
    touching every one of them for no gain. Subclassing `str` lets the structured code travel
    with the sentence, and lets it travel for free.

    On top of the sentence it carries `code` (what the desktop app translates), `params` (the
    numbers that sentence needs) and `family` (does the operator need to go and look).
    """

    code: str
    params: Dict[str, Any]
    family: str

    def __new__(cls, code: str, family: str, text: str, params: Dict[str, Any]) -> "StopReason":
        reason = super().__new__(cls, text)
        reason.code = code
        reason.family = family
        reason.params = dict(params)
        return reason

    @property
    def text(self) -> str:
        """The English sentence. Same value as the object itself; named for readability."""
        return str(self)

    def event_fields(self) -> Dict[str, Any]:
        """The fields to merge into the ``session_stop`` event.

        Purely additive: ``reason`` keeps carrying the legacy sentence, so a desktop build that
        predates the catalogue behaves exactly as before, while a current one reads the code.
        """
        return {
            "reason": self.text,
            "reason_code": self.code,
            "reason_params": dict(self.params),
        }


def _reason(code: str, family: str, text: str, **params: Any) -> StopReason:
    return StopReason(code, family, text, params)


# -- ok: the run stopped as expected -------------------------------------------
#
# Limits first: duration, profiles, follows, likes, the warmup caps, the hashtag budget.

def duration_cap(minutes: Any) -> StopReason:
    # `minutes` rather than `limit_minutes`: the param names become the placeholders of the
    # translated sentence, so they are read by whoever writes the translations.
    return _reason(
        "duration_cap", FAMILY_OK,
        f"Maximum session duration reached ({minutes} minutes)",
        minutes=minutes,
    )


def profiles_cap(count: Any, limit: Any) -> StopReason:
    return _reason(
        "profiles_cap", FAMILY_OK,
        f"Profiles limit reached ({count}/{limit})",
        count=count, limit=limit,
    )


def follows_cap(count: Any, limit: Any) -> StopReason:
    return _reason(
        "follows_cap", FAMILY_OK,
        f"Follows limit reached ({count}/{limit})",
        count=count, limit=limit,
    )


def likes_cap(count: Any, limit: Any) -> StopReason:
    return _reason(
        "likes_cap", FAMILY_OK,
        f"Likes limit reached ({count}/{limit})",
        count=count, limit=limit,
    )


def daily_budget(count: Any, limit: Any) -> StopReason:
    return _reason(
        "daily_budget", FAMILY_OK,
        f"Daily action budget reached ({count}/{limit})",
        count=count, limit=limit,
    )


def unfollows_cap(count: Any, limit: Any) -> StopReason:
    """The session made the unfollows it was asked for (the page's "Maximum d'unfollows")."""
    return _reason(
        "unfollows_cap", FAMILY_OK,
        f"Unfollows limit reached ({count}/{limit})",
        count=count, limit=limit,
    )


def daily_unfollow_budget(count: Any, limit: Any) -> StopReason:
    """The day's unfollow budget from the warmup policy is spent (a budget of its own)."""
    return _reason(
        "daily_unfollow_budget", FAMILY_OK,
        f"Daily unfollow budget reached ({count}/{limit})",
        count=count, limit=limit,
    )


def session_action_cap(count: Any, limit: Any) -> StopReason:
    return _reason(
        "session_action_cap", FAMILY_OK,
        f"Session action cap reached ({count}/{limit})",
        count=count, limit=limit,
    )


def posts_cap(count: Any, limit: Any) -> StopReason:
    """A posts budget spent: the hashtag's posts engaged, the Feed's posts browsed or liked. Legacy
    text is the bare code ``budget_reached``."""
    return _reason(
        "posts_cap", FAMILY_OK,
        "budget_reached",
        count=count, limit=limit,
    )


# Then: nothing left to process.

def end_of_list(seen: int, total: int) -> StopReason:
    # The legacy sentence groups thousands (`:,`); reproduce it exactly, separators included.
    return _reason(
        "end_of_list", FAMILY_OK,
        f"End of followers list ({seen:,}/{total:,} seen)",
        seen=seen, total=total,
    )


def end_of_list_repeated() -> StopReason:
    return _reason(
        "end_of_list_repeated", FAMILY_OK,
        "End of followers list (same profiles repeated)",
    )


def end_of_list_suggestions() -> StopReason:
    return _reason(
        "end_of_list_suggestions", FAMILY_OK,
        "End of followers list (suggestions section)",
    )


def no_new_profiles(seen: Any) -> StopReason:
    return _reason(
        "no_new_profiles", FAMILY_OK,
        f"No new followers found ({seen} profiles seen)",
        seen=seen,
    )


def known_streak(streak: Any, seen: Any) -> StopReason:
    return _reason(
        "known_streak", FAMILY_OK,
        f"No new followers after {streak} known usernames in a row ({seen} seen)",
        streak=streak, seen=seen,
    )


def scroll_budget(scrolls: Any, seen: Any) -> StopReason:
    """The loop's own scroll allowance ran out, mid-list.

    Not a source that ended: a run stopped by this has followers left to work and budget left
    to spend. It reached a ceiling internal to the loop — including the gestures a private-zone
    transport bills to the same allowance, which is deliberate (a transport that under-reports
    lets a run fling past its cap). Saying so is what separates it from a run that finished.
    """
    return _reason(
        "scroll_budget", FAMILY_OK,
        f"Scroll allowance exhausted ({scrolls} scrolls, {seen} usernames seen)",
        scrolls=scrolls, seen=seen,
    )


def scroll_streak(scrolls: Any, seen: Any) -> StopReason:
    return _reason(
        "scroll_streak", FAMILY_OK,
        f"No new followers after {scrolls} scroll attempts ({seen} seen)",
        scrolls=scrolls, seen=seen,
    )


#: Codes a caller may still pass as a plain string. Only the FAILED ones need listing: anything
#: absent keeps the caller's default, which is the safe direction.
_FAMILY_BY_CODE = {
    "navigation_lost": FAMILY_FAILED,
    "stuck_at_top": FAMILY_FAILED,
    "action_blocked": FAMILY_FAILED,
    "unfollow_unconfirmed": FAMILY_FAILED,
    "no_account": FAMILY_FAILED,
    "list_unavailable": FAMILY_FAILED,
    "followers_list_unavailable": FAMILY_FAILED,
    "source_not_found": FAMILY_FAILED,
    "empty_plan": FAMILY_FAILED,
    "device_disconnected": FAMILY_FAILED,
    "target_app_crashed": FAMILY_FAILED,
    "desktop_gone": FAMILY_FAILED,
    "account_challenge": FAMILY_FAILED,
    "network_lost": FAMILY_FAILED,
    "phone_locked": FAMILY_FAILED,
    "like_unconfirmed": FAMILY_FAILED,
}


def sources_exhausted() -> StopReason:
    return _reason(
        "sources_exhausted", FAMILY_OK,
        "Sources exhausted (no further progress)",
    )


def no_valid_post() -> StopReason:
    return _reason("no_valid_post", FAMILY_OK, "no_valid_post")


def no_new_post() -> StopReason:
    return _reason("no_new_post", FAMILY_OK, "no_new_post")


def posts_examined_cap(examined: Any, limit: Any) -> StopReason:
    """Hashtag examined-posts ceiling. Legacy text is the bare code ``max_posts_examined``."""
    return _reason(
        "posts_examined_cap", FAMILY_OK,
        "max_posts_examined",
        examined=examined, limit=limit,
    )


# Then: the requested work is done.

def completed(interactions: Any) -> StopReason:
    return _reason(
        "completed", FAMILY_OK,
        f"Workflow completed ({interactions} interactions)",
        interactions=interactions,
    )


# -- failed: the run did not run ------------------------------------------------
#
# Includes an empty plan and a missing target list. Neither is a crash, but both mean the same
# thing to the operator: it did not run, go and look at the settings.

def action_blocked() -> StopReason:
    """Instagram is showing "Try again later": it is rate-limiting this account right now.

    Told apart from `navigation_lost` on purpose. They looked identical from the outside — the
    run cannot reach its list either way — but they call for opposite moves: a lost navigation
    is worth retrying, a block is worth stopping on. Five runs filed as lost navigation were
    this dialog, and the difference decides whether the next gesture makes things worse.
    """
    return _reason("action_blocked", FAMILY_FAILED, "action_blocked")


def unfollow_unconfirmed(count: Any) -> StopReason:
    """Several unfollows in a row the screen did not confirm: a silent refusal, or an unreadable
    row. Tapping on would repeat the refused action, the pattern that ends in a block."""
    return _reason(
        "unfollow_unconfirmed", FAMILY_FAILED,
        f"{count} unfollows in a row not confirmed by the screen",
        count=count,
    )


def following_list_unproven(seen: Any, expected: Any) -> StopReason:
    """The read of our following list proved nothing (no row read, a read cut short): the base
    it would decide on is unchecked, so no unfollow is decided on it (`workflows/automation/unfollow/list_proof.py`)."""
    total = "?" if expected is None else expected
    return _reason(
        "following_list_unproven", FAMILY_FAILED,
        f"Following list not proven read ({seen} of {total}): no unfollow on an unchecked base",
        seen=seen, expected=total,
    )


def followers_list_unproven(seen: Any, expected: Any) -> StopReason:
    """The read of our followers list, in the full sync, proved nothing: fewer followers than the
    tab's count once the reload waits were given. The followers read are recorded; the list did
    open, so this is not `list_unavailable` (`workflows/automation/unfollow/list_proof.py`)."""
    total = "?" if expected is None else expected
    return _reason(
        "followers_list_unproven", FAMILY_FAILED,
        f"Followers list not proven read ({seen} of {total})",
        seen=seen, expected=total,
    )


def fans_list_unproven(seen: Any, expected: Any) -> StopReason:
    """The fans category of our followers list was read in part: fewer fans than the size the
    category announces (171 of 537 on a Pixel 6a, Instagram 447, 2026-10-24). The fans read are
    recorded, no count is given for them (`workflows/automation/unfollow/list_proof.py`)."""
    total = "?" if expected is None else expected
    return _reason(
        "fans_list_unproven", FAMILY_FAILED,
        f"Fans category not proven read ({seen} of {total}): no fans count given",
        seen=seen, expected=total,
    )


def no_unfollow_candidates(unfollowed: Any, kept: Any) -> StopReason:
    """The unfollow has nobody (left) to unfollow: every account it follows is kept by a rule
    (whitelist, bot follows only, delay, mode) or was handled already. An expected end: a run
    that finds nothing to clean is not a failure, and must not relaunch its syncs for nothing."""
    return _reason(
        "no_unfollow_candidates", FAMILY_OK,
        f"No account left to unfollow ({unfollowed} unfollowed, {kept} kept by the rules)",
        unfollowed=unfollowed, kept=kept,
    )


def no_account() -> StopReason:
    """The bot could not tell which account is logged in: nothing can be decided for it."""
    return _reason("no_account", FAMILY_FAILED, "no_account")


def stuck_at_top(scans: Any) -> StopReason:
    """Scrolling stopped advancing: the same head of list came back N scans in a row."""
    return _reason(
        "stuck_at_top", FAMILY_FAILED,
        f"Stuck at the top of the list ({scans} scans without advancing)",
        scans=scans,
    )


def navigation_lost() -> StopReason:
    return _reason("navigation_lost", FAMILY_FAILED, "navigation_lost")


def list_unavailable() -> StopReason:
    """Followers list gone (suggestions screen / navigation drift)."""
    return _reason("list_unavailable", FAMILY_FAILED, "followers_list_unavailable")


def source_not_found() -> StopReason:
    """The source account is not found: its answered search lists it nowhere, and its deep link,
    when tried, shows no profile. This source only: the next one takes over."""
    return _reason("source_not_found", FAMILY_FAILED, "source_not_found")


def empty_plan() -> StopReason:
    return _reason("empty_plan", FAMILY_FAILED, "empty_plan")


def no_targets() -> StopReason:
    return _reason("no_targets", FAMILY_FAILED, "no_targets")


def daily_budget_unreadable(failures: Any) -> StopReason:
    """The daily-budget guard could not be evaluated, several attempts in a row.

    Fail-open is the right default for a DIAGNOSTIC and the wrong one for a PROTECTION, because
    the two errors do not cost the same. This cap exists so a young account does not get banned:
    applying it wrongly costs a shortened run, not applying it when it should have costs the
    account. Reading nothing used to mean "no cap", every time and silently -- so a locked DB or
    a schema that moved switched the guard off with nothing but a log line to say so.

    One failure still changes nothing: reads fail transiently and a run must not die for that.
    Several in a row mean the protection is no longer evaluable, and a protection you cannot
    evaluate has stopped protecting.
    """
    return _reason(
        "daily_budget_unreadable", FAMILY_FAILED,
        f"Daily budget unreadable ({failures} consecutive read failures)",
        failures=failures,
    )


def crashed(error: Any) -> StopReason:
    """The run died on an unhandled exception.

    The critical catch used to log, mark the row ERROR and return — without emitting
    ``session_stop``. The desktop's live card then hung forever on a run that was already dead,
    and the session kept no motive at all. A crash is a stop reason like any other; it is simply
    the one nobody had declared.
    """
    text = str(error).strip() or error.__class__.__name__
    return _reason("crashed", FAMILY_FAILED, f"Workflow crashed: {text[:200]}", error=text[:200])


def device_disconnected(detail: Any = None) -> StopReason:
    """The link between the desktop and the phone dropped mid-run.

    It used to be indistinguishable from a stale selector: both surface as "element not found".
    The guard now tells them apart, and this is the motive it deserves — FAILED, because a run
    that lost its phone did not run, whatever its counters say.

    Measured shape of the bug it ends: the phone goes into deep sleep on a night run, or a USB
    hub drops. Every device call raises, the workflow swallows them one by one — the `except`s
    are everywhere by defensive construction — and the run finishes hours later having done
    nothing. At the desk in the morning: a "completed" run, zero actions, no explanation.
    """
    text = str(detail).strip() if detail else ""
    return _reason(
        "device_disconnected",
        FAMILY_FAILED,
        f"Device disconnected{f': {text[:120]}' if text else ''}",
        detail=text[:120] or None,
    )


def target_app_crashed(signature: Any = None) -> StopReason:
    """Android is showing the target app's crash dialog.

    A crashed app is a clean stop, not a page to close: the bot would otherwise keep looking for
    buttons in an application that is no longer there, and file the run as completed.
    """
    text = str(signature).strip() if signature else ""
    return _reason(
        "target_app_crashed",
        FAMILY_FAILED,
        f"Target app crashed{f' ({text[:80]})' if text else ''}",
        signature=text[:80] or None,
    )


def desktop_gone() -> StopReason:
    """The desktop app that launched the run disappeared while it was running.

    A crash, a forced stop, a window closed without its shutdown: the phone still answers, but
    nobody reads the bridge's events any more and nobody can stop it. The bridge notices on its
    own (``bridges/common/owner_watchdog.py``) and ends the run here rather than acting
    unsupervised. FAILED, because the run did not go where it was set to go; it is the same
    situation as the desktop's ``run_lost``, except that the bot was there to write the motive.
    """
    return _reason("desktop_gone", FAMILY_FAILED, "Desktop app gone")


def account_challenge() -> StopReason:
    """Instagram is checking the account (its challenge screen: « Confirm you're a real person »).

    Told apart from `navigation_lost`, which it used to end as: the run looked for its tab bar
    three times fifteen seconds on a screen it did not know. Nothing is tapped on that screen, and
    no run goes on that account until the operator has passed the check by hand on the phone
    (which may ask for an Instagram update, 2026-10-24).
    """
    return _reason("account_challenge", FAMILY_FAILED, "Instagram is checking the account")


def network_lost(detail: Any = None) -> StopReason:
    """The phone lost its network during the run: no mobile data, no Wi-Fi that answers.

    Measured by the network watch (``shared/device/network_watch.py``), never read on the screen:
    offline, the profile a run opens shows « User not found », the very screen of a deleted account,
    and the feed shows its cache. FAILED: the run did not go where it was set to go.

    It does not say that nothing was done. A like given offline (C57S, Instagram 410, October 2026)
    turned the heart red, was counted, and was still there once the network was back and Instagram
    restarted: Instagram keeps such a gesture and sends it later, maybe in a burst with the others.
    What the run counted before the stop stays counted.
    """
    text = str(detail).strip() if detail else ""
    return _reason(
        "network_lost",
        FAMILY_FAILED,
        f"Network lost{f': {text[:120]}' if text else ''}",
        detail=text[:120] or None,
    )


def phone_locked() -> StopReason:
    """The screen locked during the run and the lock stayed once asked to go (a code, on most phones).

    Told apart from `navigation_lost`, which it would end as: on a lock screen every selector misses
    and every tap lands nowhere. The operator unlocks the phone, or keeps it from locking, and launches again.
    """
    return _reason("phone_locked", FAMILY_FAILED, "The phone locked during the run")


def like_unconfirmed() -> StopReason:
    """Several likes in a row whose effect the screen did not show (`shared/diagnostics/like_confirmation.py`).

    A gesture was played each time, and its heart did not say liked: Instagram refused it in silence,
    or a heart now says it another way. Three in a row only leave the posts being liked; this ends
    the run on nine, when the posts after them showed none either. The counters no longer hold what
    the run did, and nobody would have known: 168 likes taken back in one evening, on no alert. The
    operator looks at the last posts by hand before launching again.
    """
    return _reason("like_unconfirmed", FAMILY_FAILED, "Several likes in a row not confirmed by the screen")


def for_halt(halt: Dict[str, Any]) -> StopReason:
    """The motive for a run stopped by the shared halt latch (``shared/diagnostics/run_halt``).

    The latch only carries a code, so that ``shared/`` never has to know this catalogue; each
    platform translates it. One translation, read by the session limits AND by the stop-signal
    handler: when the desktop disappears, whichever of the two ends the run must say so, not
    "manual stop" nor "target app crashed".
    """
    code = halt.get("code")
    if code == "device_disconnected":
        return device_disconnected(halt.get("detail"))
    if code == "action_blocked":
        return action_blocked()
    if code == "desktop_gone":
        return desktop_gone()
    if code == "account_challenge":
        return account_challenge()
    if code == "network_lost":
        return network_lost(halt.get("detail"))
    if code == "phone_locked":
        return phone_locked()
    if code == "like_unconfirmed":
        return like_unconfirmed()
    return target_app_crashed(halt.get("detail"))


def settled_by_halt(reason: Any, halt: Optional[Dict[str, Any]]) -> Any:
    """The motive a run ends on, once its stop latch has been read.

    The motive a caller names on its own is often the latch's cause seen from afar: the run lost
    its way (`navigation_lost`) BECAUSE Instagram put its account check on screen, and a run whose
    only profile could not be opened offline ran out of list and ended `completed`. The latch saw
    the cause, so its motive wins, over a failure and over an expected end alike: one rule for
    every code of the latch. A crash gives way too: a call to a phone that was unplugged or lost
    its network raises, and the operator must read « phone disconnected », not « workflow
    crashed »; the crash's trace stays in the log. Only a manual stop and a reason that already is
    the latch's keep their own motive.
    """
    if not halt:
        return reason
    if getattr(reason, "family", None) == FAMILY_MANUAL:
        return reason
    if getattr(reason, "code", None) == halt.get("code"):
        return reason
    return for_halt(halt)


# -- manual: someone pressed stop ----------------------------------------------

def manual_stop() -> StopReason:
    return _reason("manual_stop", FAMILY_MANUAL, "Manual stop (Ctrl+C)")
