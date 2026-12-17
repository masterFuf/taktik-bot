"""Who liked or commented a post, told to the app as the lists are read.

A reaction is a fact apart from the profile: it goes out for every row read, the people the base
already knows included (the scraping leaves them aside, yet their second reaction is what shows an
interest). One line per person, per post and per kind; the post's author and the run's account
have none.

A comment's text comes from another reading than its author (`read_visible_comments`), and the row
at the edge of the screen often shows its author alone: such a person waits for the next screen,
and goes out without a text once their row has left. The texts are what third parties wrote:
they go out in the event and never in the log.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional

from loguru import logger

from taktik.core.database.instagram_post_identity import canonical_post_url
from taktik.core.shared.actions.utils import ActionUtils
from taktik.core.social_media.instagram.actions.base.ipc.emitter import IPCEmitter


def texts_by_author(comments: Iterable[Dict[str, Any]]) -> Dict[str, str]:
    """What each person wrote among `comments` (`read_visible_comments`), by lower-cased handle: one
    line per comment."""
    texts: Dict[str, List[str]] = {}
    for comment in comments:
        text = (comment.get("text") or "").strip()
        lines = texts.setdefault((comment.get("username") or "").lower(), [])
        if text and text not in lines:
            lines.append(text)
    return {author: "\n".join(lines) for author, lines in texts.items() if author and lines}


class PostReactions:
    """Tells the reactions of one post, from one list (its likers or its comments)."""

    def __init__(self, kind: str, post_url: str, post_author: Optional[str] = None,
                 read_texts: Optional[Callable[[], Dict[str, str]]] = None,
                 is_run_account: Callable[[str], bool] = lambda _username: False,
                 emit: Optional[Callable[..., None]] = None):
        self.kind = kind
        self.post_url = post_url
        self.post_author = post_author
        self._read_texts = read_texts
        self._is_run_account = is_run_account
        self._emit = emit or IPCEmitter.emit_reaction_seen
        self._heard: set = set()
        self._without_text: Dict[str, str] = {}  # lower-cased handle -> handle

    def hear(self, usernames: Iterable[Optional[str]], new_screen: bool) -> None:
        """The people one reading of the list shows. `new_screen`: the list moved since the last one."""
        shown = {name.lower(): name for name in usernames if name}
        fresh = {key: name for key, name in shown.items()
                 if key not in self._heard and not self._has_no_reaction(name)}
        self._heard.update(fresh)
        if self._read_texts is None:
            for name in fresh.values():
                self._tell(name)
            return

        gone = [key for key in self._without_text if key not in shown]
        waiting = {**{k: n for k, n in self._without_text.items() if k in shown}, **fresh}
        texts = self._read_texts() if waiting and (fresh or new_screen) else {}
        for key in gone:
            self._tell_without_text(key)
        for key, name in waiting.items():
            if texts.get(key):
                self._without_text.pop(key, None)
                self._tell(name, texts[key])
            else:
                self._without_text[key] = name

    def close(self) -> None:
        """The list is left: those still waiting for their text go out without it."""
        for key in list(self._without_text):
            self._tell_without_text(key)

    def _has_no_reaction(self, username: str) -> bool:
        return self._is_run_account(username) or ActionUtils.same_username(username, self.post_author)

    def _tell_without_text(self, key: str) -> None:
        username = self._without_text.pop(key)
        logger.info(f"The comment of @{username} could not be read: told without its text")
        self._tell(username)

    def _tell(self, username: str, text: Optional[str] = None) -> None:
        self._emit(username, kind=self.kind, post_url=self.post_url, post_author=self.post_author, text=text)


def reactions_of_list(kind: Optional[str], post_url: Optional[str], post_author: Optional[str],
                      read_texts: Optional[Callable[[], Dict[str, str]]],
                      is_run_account: Callable[[str], bool]) -> Optional[PostReactions]:
    """The teller of the list about to be read; None when it shows no reaction (followers,
    following), or when the post's link is unknown: a reaction without its post proves nothing."""
    if kind is None:
        return None
    url = canonical_post_url(post_url)
    if url is None:
        logger.info(f"Link of the post unknown: its {kind}s are collected, not told as reactions")
        return None
    return PostReactions(kind, url, post_author, read_texts, is_run_account)


__all__ = ["PostReactions", "reactions_of_list", "texts_by_author"]
