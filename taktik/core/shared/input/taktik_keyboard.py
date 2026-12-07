"""
Taktik Keyboard helpers shared across Bot platforms.

This module owns IME-specific behavior for the ADB keyboard, while raw ADB
shell execution lives under `taktik.core.shared.device.adb`.
"""

import atexit
import base64
import os
import threading
import time
from typing import Dict, NamedTuple, Optional

from loguru import logger

from taktik.core.shared.device.adb import run_adb_shell
from taktik.core.shared.telemetry import emit_step


TAKTIK_KEYBOARD_PKG = "com.alexal1.adbkeyboard"
TAKTIK_KEYBOARD_IME = "com.alexal1.adbkeyboard/.AdbIME"
IME_MESSAGE_B64 = "ADB_INPUT_B64"
IME_CLEAR_TEXT = "ADB_CLEAR_TEXT"
# The keyboard given back when the phone's own was already the ADB one (Gboard, on the Pixels).
GBOARD_IME = "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME"
# uiautomator2 switches to its OWN input keyboard for send_keys, clear_text, hide_keyboard: an ADB
# keyboard too, never a keyboard to give back.
UIAUTOMATOR_IME = "com.github.uiautomator/.AdbKeyboard"
ADB_IMES = frozenset({TAKTIK_KEYBOARD_IME, UIAUTOMATOR_IME})
_READ_DEFAULT_IME = "settings get secure default_input_method"
# What the phone's shell answers, followed by its input method, instead of broadcasting to a
# Taktik Keyboard it is not on.
_NOT_ON_TAKTIK_KEYBOARD = "NOT_ON_TAKTIK_KEYBOARD"

# The keyboard each phone had before this process first switched it to the ADB one (None: it could
# not be read), given back at the end so the phone is not left on the ADB keyboard.
_original_ime: Dict[str, Optional[str]] = {}
_restore_lock = threading.Lock()
_atexit_registered = False

# Set by the desktop app on every bridge it starts (the owner watchdog reads it too). The app then
# gives the keyboard back itself, once no other run is left on the phone: a bridge that did it at
# its own exit would pull the keyboard from under another run still typing there.
DESKTOP_OWNER_ENV = "TAKTIK_DESKTOP_PID"


def _desktop_gives_keyboard_back() -> bool:
    return bool(os.environ.get(DESKTOP_OWNER_ENV, "").strip())


def _clean_ime(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip()
    return value if value and value != "null" else None


def _read_default_ime(device_id: str) -> Optional[str]:
    return _clean_ime(run_adb_shell(device_id, _READ_DEFAULT_IME))


class KeyboardBroadcast(NamedTuple):
    """What became of a broadcast to the Taktik Keyboard (`_broadcast_to_taktik_keyboard`)."""

    #: False: the phone was on another input method, nothing was broadcast.
    sent: bool
    #: Android's answer to the broadcast when sent; otherwise the input method the phone is on.
    answer: str


def _broadcast_to_taktik_keyboard(device_id: str, intent: str) -> KeyboardBroadcast:
    """`am broadcast <intent>` to the Taktik Keyboard, only if the phone is on it at that moment.

    The phone's shell reads its input method and broadcasts in the SAME adb command: a keyboard is
    never trusted from an earlier look. uiautomator2 switches the phone to its own keyboard for
    `send_keys`, `clear_text` and `hide_keyboard`; a text broadcast after that reaches no one, and
    nothing says so. The check adds no adb command (checked on a Pixel 4a, Android 13: a read of
    the keyboard alone takes 77 ms, median of 20).
    """
    answer = run_adb_shell(
        device_id,
        f'ime=$({_READ_DEFAULT_IME}); if [ "$ime" = "{TAKTIK_KEYBOARD_IME}" ]; '
        f'then am broadcast {intent}; else echo "{_NOT_ON_TAKTIK_KEYBOARD} $ime"; fi',
    ) or ""
    if answer.strip().startswith(_NOT_ON_TAKTIK_KEYBOARD):
        current = answer.strip()[len(_NOT_ON_TAKTIK_KEYBOARD):].strip()
        logger.debug(f"Phone {device_id} is on {current or 'no input method'}, not Taktik Keyboard: nothing broadcast")
        return KeyboardBroadcast(sent=False, answer=current)
    return KeyboardBroadcast(sent=True, answer=answer)


def _android_selected(answer: Optional[str], ime: str) -> bool:
    """Does Android's answer to `ime set <ime>` say it selected `ime`?

    Measured on a Pixel 4a (Android 13). Success, on stdout: "Input method <ime> selected for
    user #0". Refusal of an input method the phone does not have, on stderr with exit code 255:
    "Unknown input method <ime> cannot be selected for user #0". `run_adb_shell` hands back both
    streams as one text, without the exit code, and both answers contain "selected": only the
    success line naming this input method counts.

    Measured on a Blackview A80 Pro (Android 9): "Input method <ime>  selected", two spaces and
    nothing after; the refusal is a Java exception ("Unknown id: <ime>"). The words are compared,
    not the spaces between them.
    """
    expected = ["Input", "method", ime, "selected"]
    return any(line.split()[:4] == expected for line in (answer or "").splitlines())


def _android_does_not_know(answer: Optional[str], ime: str) -> bool:
    """Does Android's answer to `ime set <ime>` say the phone has no such input method?

    Pixel 4a (Android 13): "Unknown input method <ime> cannot be selected for user #0". Blackview
    A80 Pro (Android 9): a Java exception, "Unknown id: <ime>". Any other refusal (a phone that
    answers nothing, an adb error) is not an absence.
    """
    return any("Unknown" in line and ime in line for line in (answer or "").splitlines())


def _switch_input_method(device_id: str, ime: str) -> bool:
    """Make `ime` the phone's input method. True only when Android says it selected it AND the
    phone's input method then reads `ime`; otherwise the log says what Android answered, or
    which input method the phone is on."""
    answer = run_adb_shell(device_id, f"ime set {ime}")
    if not _android_selected(answer, ime):
        if ime == TAKTIK_KEYBOARD_IME and _android_does_not_know(answer, ime):
            # The engine never installs its keyboard: the desktop app does, the command line user must.
            logger.error(
                f"Taktik Keyboard ({TAKTIK_KEYBOARD_PKG}) is not installed on {device_id}: "
                f"`adb -s {device_id} install TaktikKeyboard.apk` (see \"Requirements\" in the README)"
            )
            return False
        logger.warning(f"Android did not select {ime} on {device_id}: {(answer or '').strip() or 'no answer'}")
        return False
    current = _read_default_ime(device_id)
    if current != ime:
        logger.warning(f"Android answered that it selected {ime} on {device_id}, but the phone is on {current}")
        return False
    return True


def remember_original_keyboard(device_id: str, current: Optional[str] = None,
                               known: bool = False) -> None:
    """Remember the phone's keyboard the FIRST time this process looks at it, and arrange for it
    to be given back when the process ends (the end of the bridge, so of the session). Not when
    the desktop started this process: it gives the keyboard back itself.

    `current`/`known`: the default keyboard the caller just read, to spare a second adb call. The
    first look happens in `is_taktik_keyboard_active`, which every typing path runs BEFORE deciding
    to switch: remembering only in `activate_taktik_keyboard` missed every phone already on the
    ADB keyboard (the switch is skipped there), so the Pixels were never given anything back.
    """
    global _atexit_registered
    with _restore_lock:
        if device_id in _original_ime:
            return
        if known:
            _original_ime[device_id] = _clean_ime(current)
        else:
            try:
                _original_ime[device_id] = _read_default_ime(device_id)
            except Exception as exc:  # the switch goes on; the restore falls back on another keyboard
                logger.debug(f"Could not read the keyboard of {device_id}: {exc}")
                _original_ime[device_id] = None
        if not _atexit_registered and not _desktop_gives_keyboard_back():
            atexit.register(restore_all_keyboards)
            _atexit_registered = True


def _fallback_keyboard(device_id: str) -> Optional[str]:
    """The first enabled keyboard that is not the ADB one, Gboard first."""
    enabled = [line.strip() for line in (run_adb_shell(device_id, "ime list -s") or "").splitlines()
               if line.strip() and line.strip() not in ADB_IMES]
    if GBOARD_IME in enabled:
        return GBOARD_IME
    return enabled[0] if enabled else None


def restore_original_keyboard(device_id: str) -> bool:
    """Give the phone back the keyboard it had before the session. One safety net: when that
    keyboard was already the ADB one (or unreadable), the first other enabled keyboard, Gboard
    first. Does nothing for a phone this process never switched. Never raises."""
    with _restore_lock:
        if device_id not in _original_ime:
            return False
        original = _original_ime.pop(device_id)
    try:
        target = original if original and original not in ADB_IMES else _fallback_keyboard(device_id)
        if not target:
            logger.warning(f"No keyboard to give back to {device_id}: the ADB keyboard stays")
            return False
        restored = _switch_input_method(device_id, target)
        if restored:
            logger.info(f"Keyboard of {device_id} given back: {target}")
        else:
            logger.warning(f"Keyboard of {device_id} not given back ({target})")
        return restored
    except Exception as exc:
        logger.warning(f"Keyboard of {device_id} not given back: {exc}")
        return False


def restore_all_keyboards() -> int:
    """Give every phone this process switched its keyboard back. Run at the process exit."""
    return sum(1 for device_id in list(_original_ime) if restore_original_keyboard(device_id))


def is_taktik_keyboard_active(device_id: str) -> bool:
    """Is Taktik Keyboard (ADB Keyboard) the phone's input method? Read on the phone every time:
    uiautomator2 may have switched it since the last look."""
    try:
        current = _read_default_ime(device_id)
        # The first look at this phone's keyboard in this process: what the session will give back.
        remember_original_keyboard(device_id, current=current, known=True)
        return current == TAKTIK_KEYBOARD_IME
    except Exception as exc:
        logger.warning(f"Cannot read the keyboard of {device_id}, taken as not Taktik Keyboard: {exc}")
        return False


#: How long a switch may take before the text is sent anyway. Measured on a Pixel 4a: 0.37 s.
_BIND_TIMEOUT_SECONDS = 3.0
_BIND_POLL_SECONDS = 0.1

#: The connection flag of the `mCurId=` line: `mHaveConnection=` on a Pixel 4a (Android 13),
#: `mHaveConnect=` on a Blackview A80 Pro (Android 9).
_CONNECTED_FLAGS = ("mHaveConnection=true", "mHaveConnect=true")


def _taktik_keyboard_bound(device_id: str) -> Optional[bool]:
    """Is the ADB keyboard the input method Android has bound, with a live connection?

    Up to Android 15 one line says it (`mCurId=... mHaveConnection=true ... mBoundToMethod=true`,
    `mHaveConnect=true` on Android 9).
    Android 16 writes one field per line (`mCurImeId=`, `mHasMainConnection=`, `mBoundToMethod=`)
    and has no `mCurId=`: read as "unknown", a switch there was never waited on.

    None when `dumpsys input_method` does not say (another Android version, an adb error): the
    caller then cannot wait on it and goes on as before.
    """
    out = run_adb_shell(device_id, "dumpsys input_method") or ""
    if "mCurId=" in out:
        marker = f"mCurId={TAKTIK_KEYBOARD_IME} "
        for line in out.splitlines():
            if marker in line:
                return any(flag in line for flag in _CONNECTED_FLAGS) and "mBoundToMethod=true" in line
        return False
    values: Dict[str, set] = {}
    for token in out.split():
        name, sep, value = token.partition("=")
        if sep and name in ("mCurImeId", "mHasMainConnection", "mBoundToMethod"):
            values.setdefault(name, set()).add(value)
    if "mCurImeId" not in values:
        return None
    return (TAKTIK_KEYBOARD_IME in values["mCurImeId"]
            and "true" in values.get("mHasMainConnection", ())
            and "true" in values.get("mBoundToMethod", ()))


def _wait_until_bound(device_id: str) -> None:
    """Wait until Android has bound the ADB keyboard to the focused field.

    `ime set` answers as soon as the setting is written, before the keyboard service runs: a text
    broadcast sent in that gap reaches no receiver and is lost, with nothing to say so. Since the
    phone's keyboard is given back at the end of every session (L12), every session switches again
    before its first text, and lost that text: a hashtag search on a Pixel 4a stayed empty, the
    workflow typing into the void, then ending as navigation_lost.
    """
    deadline = time.time() + _BIND_TIMEOUT_SECONDS
    while True:
        bound = _taktik_keyboard_bound(device_id)
        if bound is None or bound:
            return
        if time.time() >= deadline:
            logger.warning(f"Taktik Keyboard not bound after {_BIND_TIMEOUT_SECONDS:g} s on {device_id}")
            return
        time.sleep(_BIND_POLL_SECONDS)


def activate_taktik_keyboard(device_id: str) -> bool:
    """Activate Taktik Keyboard as the default IME (the ONE place the bot switches keyboards).

    The phone's own keyboard is remembered first and given back at the end of the session
    (`restore_original_keyboard`). Returns once Android has bound the keyboard, so the first
    text sent after a switch is not lost (`_wait_until_bound`).

    False when the phone is not on Taktik Keyboard afterwards (`_switch_input_method`): no text
    may be sent to it then.
    """
    try:
        remember_original_keyboard(device_id)
        run_adb_shell(device_id, f"ime enable {TAKTIK_KEYBOARD_IME}")
        if not _switch_input_method(device_id, TAKTIK_KEYBOARD_IME):
            logger.error(f"Taktik Keyboard not activated on {device_id}: nothing can be typed")
            return False
        _wait_until_bound(device_id)
        logger.debug("Taktik Keyboard activated")
        return True
    except Exception as exc:
        logger.error(f"Error activating Taktik Keyboard: {exc}")
        return False


def ensure_taktik_keyboard(device_id: str) -> bool:
    """Make Taktik Keyboard the phone's keyboard BEFORE the field it will type into is focused.

    Switching keyboards while a field is focused hides the keyboard on screen. TikTok's DM
    composer (47.0.3, Android 16) folds when its keyboard goes and drops the focus: every text
    and backspace sent after the switch lands nowhere, and the field keeps its hint. Switched
    before the tap, the field is focused with this keyboard already there and keeps the text.
    """
    return is_taktik_keyboard_active(device_id) or activate_taktik_keyboard(device_id)


def typing_seconds(text: str, delay_mean: int = 80, delay_deviation: int = 30) -> float:
    """How long the keyboard may still be typing `text` once its broadcast has returned.

    The keyboard (AdbIME 3.0.2) commits the first character inside the broadcast, then each
    next one after a gap drawn in [mean - deviation, mean + deviation] ms, one UTF-16 unit at a
    time. Waiting less lets the next command overtake the text: a backspace erases a letter that
    is already right, and a new broadcast replaces the text the keyboard is still walking.
    """
    units = len(text.encode("utf-16-le")) // 2
    return max(0, units - 1) * (max(0, delay_mean) + max(0, delay_deviation)) / 1000


def type_with_taktik_keyboard(
    device_id: str,
    text: str,
    delay_mean: int = 80,
    delay_deviation: int = 30,
) -> bool:
    """
    Type text using Taktik Keyboard via ADB broadcast. Returns once the keyboard has
    finished typing, worst case included (`typing_seconds`).

    The broadcast leaves only if the phone is on Taktik Keyboard at that moment
    (`_broadcast_to_taktik_keyboard`); otherwise the keyboard is switched back and the text sent
    again, once.

    Args:
        device_id: ADB device serial/ID.
        text: Text to type.
        delay_mean: Mean delay between characters in ms.
        delay_deviation: Delay deviation in ms.

    Returns:
        True if successful, False otherwise.
    """
    if not text:
        return True

    try:
        text_b64 = base64.b64encode(text.encode("utf-8")).decode("utf-8")
        intent = (
            f"-a {IME_MESSAGE_B64} --es msg {text_b64} "
            f"--ei delay_mean {delay_mean} --ei delay_deviation {delay_deviation}"
        )
        started_at = time.time()
        broadcast = _broadcast_to_taktik_keyboard(device_id, intent)
        if broadcast.answer:
            # The first look at this phone's keyboard in this process: what the session gives back.
            remember_original_keyboard(
                device_id, current=TAKTIK_KEYBOARD_IME if broadcast.sent else broadcast.answer, known=True)
        if not broadcast.sent:
            logger.debug("Taktik Keyboard not active, activating")
            if not activate_taktik_keyboard(device_id):
                logger.warning("Could not activate Taktik Keyboard")
                return False
            started_at = time.time()
            broadcast = _broadcast_to_taktik_keyboard(device_id, intent)
            if not broadcast.sent:
                logger.error(f"Phone {device_id} left Taktik Keyboard right after its activation: nothing typed")
                return False
        result = broadcast.answer
        ack_duration = time.time() - started_at

        if result and "error" not in result.lower():
            typing_time = typing_seconds(text, delay_mean, delay_deviation)
            settle_buffer = 0.15 if len(text) <= 24 else 0.3
            logger.debug(
                f"Taktik Keyboard typing {len(text)} chars "
                f"({typing_time:.1f}s, ack {ack_duration:.1f}s)"
            )
            # Telemetry: never the text itself (passwords/2FA) — only length + cadence.
            emit_step(
                "keystroke", action="type",
                length=len(text), delay_mean=delay_mean, delay_deviation=delay_deviation,
                typing_s=round(typing_time, 3), ack_s=round(ack_duration, 3),
            )
            time.sleep(typing_time + settle_buffer)
            return True

        logger.warning(f"Taktik Keyboard broadcast failed: {result}")
        return False
    except Exception as exc:
        logger.error(f"Error using Taktik Keyboard: {exc}")
        return False


def clear_text_with_taktik_keyboard(device_id: str) -> bool:
    """Clear the current text field using Taktik Keyboard. False when the phone is not on it
    (nothing sent): the caller switches the keyboard first (`ensure_taktik_keyboard`)."""
    try:
        broadcast = _broadcast_to_taktik_keyboard(device_id, f"-a {IME_CLEAR_TEXT}")
        if not broadcast.sent:
            logger.warning(f"Field not emptied on {device_id}: the phone is on {broadcast.answer or 'no input method'}")
            return False
        return bool(broadcast.answer) and "error" not in broadcast.answer.lower()
    except Exception as exc:
        logger.error(f"Error clearing text: {exc}")
        return False


def _press_backspace(device_id: str, count: int = 1) -> bool:
    """Delete `count` characters (KEYCODE_DEL = 67) — used to correct a typo."""
    ok = True
    for _ in range(max(0, count)):
        try:
            run_adb_shell(device_id, "input keyevent 67")
            time.sleep(0.04)
        except Exception as exc:
            logger.debug(f"Backspace keyevent failed: {exc}")
            ok = False
    emit_step("keystroke", action="backspace", count=max(0, count), success=ok)
    return ok


def type_text_human(
    device_id: str,
    text: str,
    *,
    typos: bool = True,
    rng=None,
    delay_mean: int = 80,
    delay_deviation: int = 30,
) -> bool:
    """Type `text` like a human: occasional adjacent-key typos that get corrected, and
    think-pauses, on top of the per-character cadence the keyboard already applies.

    Set `typos=False` for fields where a mistake must never be committed even briefly
    (passwords, 2FA codes, login usernames) — that types the exact string, cadence only.
    """
    if not text:
        return True
    if not typos:
        return type_with_taktik_keyboard(device_id, text, delay_mean, delay_deviation)

    from taktik.core.shared.behavior.typing import build_typing_plan

    ok = True
    for op in build_typing_plan(text, rng=rng):
        kind = op[0]
        if kind == "type":
            if not type_with_taktik_keyboard(device_id, op[1], delay_mean, delay_deviation):
                ok = False
        elif kind == "backspace":
            if not _press_backspace(device_id, op[1]):
                ok = False
        elif kind == "pause":
            time.sleep(op[1])
    return ok


#: Pause after emptying a field, before typing into it again.
_CLEAR_SETTLE_SECONDS = 0.4
#: Extra wait for a field that reads as the start of the expected text (still arriving).
_LATE_TEXT_SECONDS = 0.6


def read_focused_text(device) -> Optional[str]:
    """Text of the field that has the input focus, or None when none can be read.

    Read over uiautomator2's JSON-RPC (`device(focused=True).info`), not an XML dump: a dump
    turns every emoji into dots, so a correct text would never compare equal. An empty field
    may read as its hint; that never equals a text we typed.

    The focus flag is not reliable: TikTok's DM composer (47.0.3, Android 16) holds the typed
    text with focused="false" once the Taktik Keyboard has typed into it. Without a focused
    field, the screen's only text field is read; with several, none is (which one received the
    text is unknown).
    """
    for selector in ({"focused": True, "className": "android.widget.EditText"}, {"focused": True}):
        try:
            info = device(**selector).info
        except Exception as exc:
            logger.debug(f"No focused field with {selector}: {type(exc).__name__}")
            continue
        if isinstance(info, dict):
            return info.get("text") or ""
    try:
        fields = device(className="android.widget.EditText")
        count = fields.count
        if count == 1:
            info = fields.info
            if isinstance(info, dict):
                return info.get("text") or ""
        logger.warning(f"No focused field, and {count} text fields on screen: cannot read it back")
    except Exception as exc:
        logger.warning(f"Typed field not readable: {type(exc).__name__}: {exc}")
    return None


def _same_text(read: Optional[str], expected: str) -> bool:
    """Same characters in the same order; only the spacing may differ (a composer may wrap a
    long text with a line break, or trim it). A lost or extra letter is a difference."""
    if read is None:
        return False
    return " ".join(read.split()) == " ".join(expected.split())


def _first_difference(read: str, expected: str) -> int:
    for index, (a, b) in enumerate(zip(read, expected)):
        if a != b:
            return index
    return min(len(read), len(expected))


def field_holds_text(device, expected: str) -> bool:
    """Does the focused field hold exactly `expected` (outer whitespace aside)?

    A read that is only the beginning of `expected` gets one more look: the keyboard may
    still be committing its last characters.
    """
    read = read_focused_text(device)
    if _same_text(read, expected):
        return True
    if read is not None and read.strip() and expected.strip().startswith(read.strip()):
        time.sleep(_LATE_TEXT_SECONDS)
        read = read_focused_text(device)
    return _same_text(read, expected)


def type_text_checked(
    device,
    device_id: str,
    text: str,
    *,
    prefix: str = "",
    typos: bool = True,
    rng=None,
    delay_mean: int = 80,
    delay_deviation: int = 30,
) -> bool:
    """Type `text` into the focused field and make sure the field then holds exactly
    `prefix + text`, the only state from which a caller may send, post or search.

    `prefix`: what the field legitimately holds before the text (the "@name " Instagram
    prefills on a reply); the caller empties the field otherwise. After the human typing
    (`type_text_human`) the field is read back (`read_focused_text`). On any difference it is
    emptied and `prefix + text` typed again in one exact burst, then read once more. False
    when it still differs or cannot be read: the caller must not send.

    A backspace correcting a typo can be lost, and nothing else reads the field before a send.
    """
    if not text:
        return True
    expected = f"{prefix}{text}"
    typed = type_text_human(
        device_id, text, typos=typos, rng=rng,
        delay_mean=delay_mean, delay_deviation=delay_deviation,
    )
    if typed and field_holds_text(device, expected):
        emit_step("keystroke", action="verify", length=len(expected), retyped=False, success=True)
        return True

    read = read_focused_text(device)
    if read is None:
        logger.warning("Typed field cannot be read back: retyping it exactly")
    else:
        logger.warning(
            f"Typed field holds {len(read)} chars, expected {len(expected)} "
            f"(first difference at {_first_difference(read, expected)}): retyping it exactly"
        )
    clear_text_with_taktik_keyboard(device_id)
    time.sleep(_CLEAR_SETTLE_SECONDS)
    retyped = type_with_taktik_keyboard(device_id, expected, delay_mean, delay_deviation)
    ok = retyped and field_holds_text(device, expected)
    emit_step("keystroke", action="verify", length=len(expected), retyped=True, success=ok)
    if not ok:
        logger.error("The field still does not hold the requested text: nothing must be sent")
    return ok


__all__ = [
    "run_adb_shell",
    "TAKTIK_KEYBOARD_PKG",
    "TAKTIK_KEYBOARD_IME",
    "IME_MESSAGE_B64",
    "IME_CLEAR_TEXT",
    "is_taktik_keyboard_active",
    "activate_taktik_keyboard",
    "ensure_taktik_keyboard",
    "remember_original_keyboard",
    "restore_original_keyboard",
    "restore_all_keyboards",
    "GBOARD_IME",
    "UIAUTOMATOR_IME",
    "type_with_taktik_keyboard",
    "typing_seconds",
    "type_text_human",
    "type_text_checked",
    "read_focused_text",
    "field_holds_text",
    "clear_text_with_taktik_keyboard",
]
