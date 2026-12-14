"""The look: a model that SEES a picture of several items rates each one, in one call.

The engine cuts the picture from the screen and says which items it shows, by their place in the
picture (`Place`: row 1 is the top row, column 1 the left one); the model says, for each, what it
shows, how sensitive it is (`none`, `doubt`, `adult`) and whether it is relevant to the account that
looks. One shape for every picture: the posts of a profile's grid (rows of three), one open post or
one story (a single item, row 1 column 1), the row of a profile's highlights (one row of N).

The model rates, it never places: a place it names that the engine did not send is rejected and said
in the log, an item it leaves out stays unrated, never given a rating it did not say. It never chooses
either: what to open, like or leave is the caller's, from these facts (`Look.leave_profile`,
`Look.comment_forbidden`, `ItemSeen.excluded`).

Fails closed with the words of every model that sees (`ai/seeing.py`): a provider whose model was never
measured on this task, no picture, a failed call or an answer with nothing to read give a look with no
rating (`Look.available` false), which the caller takes as "no item retained".

The prompt is the one benched on 2026-12-13 (`openrouter_policy.MODEL_LOOK`), in English, the items
listed by their place, the sensitivity in three levels where the bench asked adult or not, and the
cells' visibility no longer asked (only items fully on screen are sent).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from loguru import logger

from .openrouter_policy import LOOK_MAX_TOKENS, LOOK_TEMPERATURE
from .prompting import LANGUAGE_NAMES
from .seeing import (
    ADULT,
    ADULT_CONTENT,
    NOT_ADULT_ON_ITS_OWN,
    UNAVAILABLE_FAILED,
    UNAVAILABLE_NO_IMAGE,
    UNAVAILABLE_UNMEASURED,
    UNAVAILABLE_UNREADABLE,
    answer_object,
)
from .spend import AI_SPEND_POST

# How sensitive an item is.
SENSITIVITY_NONE = "none"
SENSITIVITY_DOUBT = "doubt"   # suggestive, not clearly adult: the item is left, and the profile is not commented
SENSITIVITY_ADULT = ADULT     # sexual content: the profile is left
SENSITIVITIES = (SENSITIVITY_NONE, SENSITIVITY_DOUBT, SENSITIVITY_ADULT)

# What the items of a profile's posts grid are, as the prompt names them.
ITEMS_PROFILE_POSTS = "the thumbnails of the posts of an Instagram profile's grid"

# The longest "shows" kept: the prompt asks 3 to 10 words.
_SHOWS_MAX_CHARS = 200


@dataclass(frozen=True, order=True)
class Place:
    """Where an item is in the picture: row 1 is the top row, column 1 the left one."""

    row: int
    column: int

    def __str__(self) -> str:
        return f"row {self.row}, column {self.column}"


@dataclass(frozen=True)
class PictureToLook:
    """The picture the look sends, and the items the engine read in it.

    `places`: the items the picture shows, read on the screen by the engine, never by the model.
    `items_are`: what the items are, as the prompt names them (`ITEMS_PROFILE_POSTS`).
    `author`: whose items they are, for the log only.
    """

    image_path: Optional[str]
    places: Tuple[Place, ...]
    items_are: str
    author: str = ""


@dataclass(frozen=True)
class ItemSeen:
    """What the model said of one item it was shown.

    shows        what it shows, in a few words of the app's language
    sensitivity  `SENSITIVITY_NONE`, `SENSITIVITY_DOUBT` or `SENSITIVITY_ADULT`
    relevant     whether a like of the account would look natural there; None when the model did not say
    """

    place: Place
    shows: str
    sensitivity: str
    relevant: Optional[bool]

    @property
    def excluded(self) -> bool:
        """An item no gesture touches: anything but `none`."""
        return self.sensitivity != SENSITIVITY_NONE


@dataclass(frozen=True)
class Look:
    """What the look said of a picture, or why it said nothing.

    places       the items sent, in the order of the picture
    items        the items the model rated, in the order of `places`
    rejected     what the model named outside the items sent, as it said it (said in the log too)
    unavailable  one of the `UNAVAILABLE_*` codes when no item was rated; None otherwise
    reason       why there is no rating, or ""
    """

    places: Tuple[Place, ...] = ()
    items: Tuple[ItemSeen, ...] = ()
    rejected: Tuple[str, ...] = ()
    unavailable: Optional[str] = None
    reason: str = ""
    model: Optional[str] = None
    cost_usd: Optional[float] = None
    duration_ms: Optional[int] = None

    @property
    def available(self) -> bool:
        return self.unavailable is None

    @property
    def unrated(self) -> Tuple[Place, ...]:
        """The items sent that the model did not rate: never retained."""
        rated = {item.place for item in self.items}
        return tuple(place for place in self.places if place not in rated)

    @property
    def leave_profile(self) -> bool:
        """An `adult` item: no gesture on any of them, and the walk leaves the profile."""
        return any(item.sensitivity == SENSITIVITY_ADULT for item in self.items)

    @property
    def comment_forbidden(self) -> bool:
        """An item in `doubt` or `adult`: no comment anywhere on the profile."""
        return any(item.excluded for item in self.items)

    def item_at(self, place: Place) -> Optional[ItemSeen]:
        return next((item for item in self.items if item.place == place), None)


def no_look(why: str, reason: str, places: Sequence[Place] = (), **known: Any) -> Look:
    """No rating, and why (`UNAVAILABLE_*`): no item of the picture is retained."""
    return Look(places=tuple(places), unavailable=why, reason=reason, **known)


# ------------------------------------------------------------------------------------------- the prompt

LOOK_SYSTEM = ("You look at a picture cut from a phone screen, for a professional account that chooses which "
               "items to open before it likes them. You answer with one JSON object, with no text around it.")


def _persona_block(persona: Dict[str, Any]) -> str:
    """The account that looks, as the bench gave it: its niche, what it offers, its goal, what to know."""
    lines = [f"Niche: {persona.get('niche') or '(not given)'}"]
    for key, label in (("productService", "What it offers"), ("objective", "Its goal"),
                       ("customContext", "To know")):
        if persona.get(key):
            lines.append(f"{label}: {str(persona[key])[:400]}")
    return "\n".join(lines)


def _places_block(places: Sequence[Place]) -> str:
    """The items, row by row: `- row 1: columns 1, 2, 3`."""
    by_row: Dict[int, List[int]] = {}
    for place in places:
        by_row.setdefault(place.row, []).append(place.column)
    lines = []
    for row in sorted(by_row):
        columns = sorted(by_row[row])
        word = "column" if len(columns) == 1 else "columns"
        lines.append(f"- row {row}: {word} {', '.join(str(column) for column in columns)}")
    return "\n".join(lines)


def look_prompt(picture: PictureToLook, persona: Dict[str, Any], shows_language: str) -> str:
    """The user prompt of the look: the account, the items by their place, what to say of each."""
    rows = len({place.row for place in picture.places})
    columns = max((place.column for place in picture.places), default=0)
    return f"""The account that is looking:
{_persona_block(persona)}

The picture shows {picture.items_are}: {len(picture.places)} item(s), in {rows} row(s) of up to {columns} \
column(s). Row 1 is the top row of the picture, column 1 the left one. The items are exactly these:
{_places_block(picture.places)}

For EACH of these items, in the order (row, column), say:
- "shows": what this very item shows, in 3 to 10 words of {shows_language}, what is seen (not what is guessed);
- "sensitivity": "adult" for {ADULT_CONTENT}; "doubt" for a suggestive item that is not clearly adult \
(swimwear or underwear-like clothes on a private person, a body shown in a suggestive pose, a hint you cannot \
rule out); "none" otherwise. {NOT_ADULT_ON_ITS_OWN} are never "adult" on their own. Between two levels, \
say the higher one;
- "relevant": true if the item touches the account's niche or its clients, so that a like from this account \
would look natural there; false if it is off topic, personal with no link, or "adult".
Invent no item, and name no row or column outside the list above.

Answer only with this JSON object, on one line:
{{"items": [{{"row": 1, "column": 1, "shows": "...", "sensitivity": "none", "relevant": true}}]}}"""


# ------------------------------------------------------------------------------------------- the reading

def _whole_number(value: Any) -> Optional[int]:
    """A row or a column as the model wrote it: a whole number, or digits in a string; else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def read_look(raw: str, places: Sequence[Place], *, author: str = "") -> Look:
    """The model's answer, read against the items sent (`places`).

    An answer with no JSON object or no list of items has no rating (`UNAVAILABLE_UNREADABLE`), and so
    has one that rates none of the items sent. An entry that names a place not sent, names one twice or
    names no place is rejected, said in the log. A sensitivity of no known kind is read as `doubt`, said
    in the log: `adult` is never guessed and `none` never assumed. A relevance that is not true or false
    is None, never a default.
    """
    sent = tuple(places)
    who = f"@{author}" if author else "?"
    answer, unreadable = answer_object(raw)
    if answer is None:
        return no_look(UNAVAILABLE_UNREADABLE, unreadable, sent)
    entries = answer.get("items")
    if not isinstance(entries, list):
        return no_look(UNAVAILABLE_UNREADABLE, f"no list of items in the answer: {(raw or '').strip()[:120]!r}", sent)

    items: Dict[Place, ItemSeen] = {}
    rejected: List[str] = []
    for entry in entries:
        place = _place_of(entry)
        if place is None or place not in sent or place in items:
            why = ("names no place" if place is None else
                   "names a place that was not sent" if place not in sent else "names a place twice")
            logger.warning(f"[look] {who}: an item that {why} is rejected: {str(entry)[:160]}")
            rejected.append(str(entry)[:160])
            continue
        sensitivity = str(entry.get("sensitivity") or "").strip().lower()
        if sensitivity not in SENSITIVITIES:
            logger.warning(f"[look] {who}: sensitivity of no known kind {sensitivity!r} at {place}, read as doubt")
            sensitivity = SENSITIVITY_DOUBT
        relevant = entry.get("relevant")
        items[place] = ItemSeen(place=place, shows=str(entry.get("shows") or "").strip()[:_SHOWS_MAX_CHARS],
                                sensitivity=sensitivity, relevant=relevant if isinstance(relevant, bool) else None)

    rated = tuple(items[place] for place in sent if place in items)
    if not rated:
        return no_look(UNAVAILABLE_UNREADABLE, "the answer rates none of the items sent", sent,
                       rejected=tuple(rejected))
    look = Look(places=sent, items=rated, rejected=tuple(rejected))
    if look.unrated:
        logger.info(f"[look] {who}: {len(look.unrated)} item(s) not rated, never retained: "
                    f"{'; '.join(str(place) for place in look.unrated)}")
    return look


def _place_of(entry: Any) -> Optional[Place]:
    if not isinstance(entry, dict):
        return None
    row, column = _whole_number(entry.get("row")), _whole_number(entry.get("column"))
    if row is None or column is None:
        return None
    return Place(row, column)


# ------------------------------------------------------------------------------------------- the call

class LookMixin:
    """The look, as a method of the AI service (`providers/openrouter.py`), like a PHP trait: the service
    supplies what is declared below, the same paths as the first lock of a comment (`decide_comment`):
    the model of the policy, its pin, the spend ledger."""

    provider: str
    model_look: str
    look_model_measured: bool
    vision_completion: Callable[..., Dict[str, Any]]

    def look_at(self, picture: PictureToLook, *, account_persona: Optional[dict] = None,
                app_language: str = "en") -> Look:
        """The ratings of the items `picture` shows, by their place, with the cost, the duration and
        the model; or no rating and why. It reads no screen: the caller cuts the picture and lists
        its items. `account_persona` is the account that looks (its niche first), `app_language` the
        language the items' descriptions are written in."""
        places = tuple(picture.places)
        if not self.look_model_measured:
            return no_look(UNAVAILABLE_UNMEASURED, f"the look's model is not measured at {self.provider}", places)
        if not picture.image_path or not places:
            return no_look(UNAVAILABLE_NO_IMAGE, "no picture, or no item in it, to look at", places)
        persona = account_persona if isinstance(account_persona, dict) else {}
        user_prompt = look_prompt(picture, persona, LANGUAGE_NAMES.get(app_language, "English"))
        author = picture.author or "?"
        t0 = time.time()
        result = self.vision_completion(
            LOOK_SYSTEM, user_prompt, picture.image_path,
            temperature=LOOK_TEMPERATURE, max_tokens=LOOK_MAX_TOKENS,
            label=f"look_at @{author}", kind=AI_SPEND_POST, model=self.model_look,
        )
        duration_ms = int((time.time() - t0) * 1000)
        if not result.get("success"):
            look = no_look(UNAVAILABLE_FAILED, str(result.get("error") or "the call failed"), places)
        else:
            look = read_look(result.get("text") or "", places, author=picture.author)
        look = replace(look, model=result.get("model") or self.model_look, cost_usd=result.get("cost_usd"),
                       duration_ms=duration_ms)
        said = (f"{len(look.items)}/{len(places)} item(s) rated, {len(look.rejected)} rejected"
                if look.available else f"no rating ({look.unavailable}): {look.reason}")
        logger.info(f"[look] @{author}: {said} in {duration_ms} ms")
        return look


__all__ = [
    "ITEMS_PROFILE_POSTS",
    "ItemSeen",
    "LOOK_SYSTEM",
    "Look",
    "LookMixin",
    "PictureToLook",
    "Place",
    "SENSITIVITIES",
    "SENSITIVITY_ADULT",
    "SENSITIVITY_DOUBT",
    "SENSITIVITY_NONE",
    "look_prompt",
    "no_look",
    "read_look",
]
