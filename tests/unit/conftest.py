"""
Shared pytest fixtures for the TAKTIK bot test suite.

No test touches the operator's database. DB tests get a temp-file base (`db`, `conn`,
`tmp_path`). The guard below enforces it: before `taktik` is imported it moves the default data
folder into a throwaway directory, then fails any test that opens a SQLite base there or
anything in the operator's own data folder, even when the code under test swallows the error.
"""
import logging
import os
import pathlib
import shutil
import site
import sys
import tempfile
import threading
import traceback
import urllib.parse

import pytest
from unit.paths import CORE

_DATA_FOLDER = "taktik-desktop"
_CORE_ROOT = str(CORE)


def _operator_data(env):
    """Folders and files where the bot finds the operator's data on its own."""
    home = os.path.expanduser("~")
    folders = [
        os.path.join(home, _DATA_FOLDER),
        os.path.join(home, ".config", _DATA_FOLDER),
        os.path.join(home, "Library", "Application Support", _DATA_FOLDER),
    ]
    if env.get("APPDATA"):
        folders.append(os.path.join(env["APPDATA"], _DATA_FOLDER))
    if env.get("TAKTIK_DATA_DIR"):
        folders.append(env["TAKTIK_DATA_DIR"])
    files = [env["TAKTIK_DB_PATH"]] if env.get("TAKTIK_DB_PATH") else []
    return folders, files


class RealDatabaseAccess(PermissionError):
    """A test reached a base it must never open."""


class _RealDatabaseGuard:
    """Audit hook refusing, before the file is touched:

    - any open of the operator's data (folders, or the `TAKTIK_DB_PATH` file and its -wal/-shm);
    - any SQLite open in the default data folder, where an accessor lands when nothing injected
      a base.
    """

    def __init__(self, sealed_folders, sealed_files, default_folder):
        self._sealed_folders = [self._norm(p) for p in sealed_folders]
        self._sealed_files = [self._norm(p) for p in sealed_files]
        self._default_folder = self._norm(default_folder)
        self._hits = []
        self._local = threading.local()

    @staticmethod
    def _norm(path):
        return os.path.normcase(os.path.abspath(path))

    @staticmethod
    def _under(path, folder):
        return path == folder or path.startswith(folder + os.sep)

    def _target(self, name):
        try:
            raw = os.fsdecode(os.fspath(name))
        except TypeError:
            return None
        if raw.startswith("file:"):
            raw = urllib.parse.unquote(raw[5:].split("?", 1)[0])
            stripped = raw.lstrip("/")
            if stripped[1:2] == ":":
                raw = stripped
        if raw in ("", ":memory:"):
            return None
        return self._norm(raw)

    def _refused(self, event, path):
        if any(path == f or path.startswith(f + "-") for f in self._sealed_files):
            return True
        if any(self._under(path, folder) for folder in self._sealed_folders):
            return True
        return event == "sqlite3.connect" and self._under(path, self._default_folder)

    def __call__(self, event, args):
        if (event != "sqlite3.connect" and event != "open") or not args:
            return
        if getattr(self._local, "busy", False):
            return
        path = self._target(args[0])
        if path is None or not self._refused(event, path):
            return
        self._local.busy = True
        try:
            frames = traceback.StackSummary.extract(
                traceback.walk_stack(sys._getframe(1)), limit=40, lookup_lines=False)
            where = [f"{os.path.relpath(f.filename, _CORE_ROOT)}:{f.lineno} in {f.name}"
                     for f in frames if f.filename.startswith(_CORE_ROOT)
                     and f.filename != __file__]
            self._hits.append((event, path, where[:10]))
        finally:
            self._local.busy = False
        raise RealDatabaseAccess(f"tests never open {path}")

    def take(self):
        hits, self._hits = self._hits, []
        return hits

    @staticmethod
    def explain(hits, previous=None):
        lines = ["Opened a base a test must never open (tests/unit/conftest.py guard):"]
        for event, path, where in hits:
            lines.append(f"  {event} {path}")
            lines.extend(f"      {frame}" for frame in where)
        lines.append("Give it a throwaway base: the `db`/`conn` fixtures, `tmp_path`, or a "
                     "monkeypatched accessor (`get_local_database`, the facade's `_db`).")
        if previous is not None:
            lines.extend(["", str(previous)])
        return "\n".join(lines)


_OPERATOR_FOLDERS, _OPERATOR_FILES = _operator_data(os.environ)
_THROWAWAY_APPDATA = tempfile.mkdtemp(prefix="taktik-tests-appdata-")
# Python derives the user site-packages from APPDATA on Windows, and from the home folder
# elsewhere: subprocesses keep the real one.
os.environ.setdefault("PYTHONUSERBASE", site.getuserbase())
# The bot's default data folder is under APPDATA on Windows and under the home folder on Linux
# and macOS (`platform_data_dir`); `~` is HOME there, USERPROFILE on Windows. All of them point
# into the throwaway folder, so the default is a throwaway one on every platform.
for _name in ("APPDATA", "HOME", "USERPROFILE"):
    os.environ[_name] = _THROWAWAY_APPDATA
for _name in ("TAKTIK_DB_PATH", "TAKTIK_DATA_DIR"):
    os.environ.pop(_name, None)
from taktik.core.shared.app_paths import platform_data_dir  # noqa: E402 - after the redirect
_DEFAULT_FOLDER = platform_data_dir()
os.makedirs(_DEFAULT_FOLDER)
# A decoy base: code that opens the default base only when it exists is caught too.
open(os.path.join(_DEFAULT_FOLDER, "taktik-data.db"), "wb").close()
_GUARD = _RealDatabaseGuard(
    sealed_folders=_OPERATOR_FOLDERS,
    sealed_files=_OPERATOR_FILES,
    default_folder=_DEFAULT_FOLDER,
)
sys.addaudithook(_GUARD)


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    outcome = yield
    hits = _GUARD.take()
    if hits:
        report = outcome.get_result()
        report.outcome = "failed"
        report.longrepr = _GUARD.explain(hits, report.longrepr)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    hits = _GUARD.take()
    if hits:
        report.outcome = "failed"
        report.longrepr = _GUARD.explain(hits, report.longrepr)
    _report_doubles_left_behind(item, call, report)


def pytest_sessionfinish(session, exitstatus):
    hits = _GUARD.take()
    if hits:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        sys.stderr.write(_GUARD.explain(hits) + "\n")


def pytest_unconfigure(config):
    for handler in list(logging.getLogger().handlers):
        if getattr(handler, "baseFilename", "").startswith(_THROWAWAY_APPDATA):
            logging.getLogger().removeHandler(handler)
            handler.close()
    shutil.rmtree(_THROWAWAY_APPDATA, ignore_errors=True)


@pytest.fixture
def real_database_guard():
    """The guard itself, for tests that trigger a refusal on purpose and `take()` it."""
    return _GUARD


@pytest.fixture
def engine_runs_installed(monkeypatch):
    """For a test whose base exists at an older version and whose subject is not the consent to
    raise it: the engine behaves as the installer's build, which raises it without asking. A test
    run from source would otherwise be refused (`versions/runner.py`, `upgrade_needs_consent`)."""
    from taktik.core.database.local.versions import runner

    monkeypatch.setattr(runner, "running_from_source", lambda: False)


@pytest.fixture(autouse=True)
def _database_singletons_start_empty():
    """A singleton left by an earlier test would serve its base here and hide an unguarded path."""
    from taktik.core import database
    from taktik.core.database.local import service

    leaked = service._local_db_instance
    if isinstance(leaked, service.LocalDatabaseService):
        leaked.close()
    service._local_db_instance = None
    database.db_service = None


from taktik.core.database.local.service import LocalDatabaseService  # noqa: E402 - after the guard
from taktik.core.database.local.schema import create_schema
from taktik.core.database.local.migrations import run_migrations, _validate_sql_identifier
from bridges.common.selector_platforms import register_selector_platforms  # noqa: E402 - after the guard

# The harness is a host: it registers the platforms' selectors the way a bridge's entry does.
register_selector_platforms()


@pytest.fixture(autouse=True)
def _each_test_is_a_run():
    """Each test begins as a run (`run_start.begin_run`, as every host begins one) and ends as one:
    no stop latch nor witness, no network watch, no failure captures, screens or foreground clock of
    an earlier test. A halt left by an earlier test stopped the loops of the next one before their
    first gesture; a capture cap it filled skipped the captures of the next one."""
    from taktik.core.shared.diagnostics.run_start import begin_run

    begin_run()
    yield
    begin_run()


@pytest.fixture(autouse=True)
def _no_keyboard_given_back_at_exit(monkeypatch):
    """No test leaves a phone whose keyboard `atexit` would "give back" with the real adb at the
    end of pytest (the keyboard switch remembers the phone's own keyboard since 2026-09-24)."""
    from taktik.core.shared.input import taktik_keyboard

    monkeypatch.setattr(taktik_keyboard, "_original_ime", {})
    monkeypatch.setattr(taktik_keyboard, "_atexit_registered", True)


@pytest.fixture(autouse=True)
def _network_door_never_reaches_adb(monkeypatch):
    """The network door the launchers open (`network_door.open_network_door`) pings the phone with
    the real adb: in a test, its measure is unreadable, which never blocks a run. A test of the door
    or a rig puts its own measure in place of this one."""
    from taktik.core.shared.device import network_door

    monkeypatch.setattr(network_door, "measure_network_baseline", lambda device_id: None)


@pytest.fixture(autouse=True)
def _screen_lock_never_reaches_adb(monkeypatch):
    """The door of a run and the watch read the lock of the screen with the real adb: in a test, its
    state is unreadable, which never blocks a run. A test of the lock puts its own reading in place."""
    from taktik.core.shared.device import screen

    monkeypatch.setattr(screen, "_dumpsys_window", lambda serial: None)


@pytest.fixture(autouse=True)
def _network_watch_never_starts(monkeypatch):
    """The door starts the run's network watch (`network_watch.start_network_watch`), a thread that
    pings the phone with the real adb every few seconds: in a test, the door starts none, even on a
    readable measure, and no watch outlives its test (`_each_test_is_a_run` stops it). A test of the
    watch starts its own."""
    from taktik.core.shared.device import network_door

    monkeypatch.setattr(network_door, "start_network_watch", lambda device_id, baseline: None)


@pytest.fixture(autouse=True)
def _no_operator_settings_file(monkeypatch, tmp_path_factory):
    """No test reads or writes the operator's `~/.taktik/api_config.json` (a saved OpenRouter key
    there would turn every "no key" test green or red depending on the machine), and no key typed
    in one test serves the next."""
    from taktik.cli.hosts import ai_key
    from taktik.core.shared.config import user_config

    path = str(tmp_path_factory.mktemp("taktik_home") / "api_config.json")
    monkeypatch.setattr(user_config, "user_config_path", lambda: path)
    monkeypatch.setattr(ai_key, "user_config_path", lambda: path)
    ai_key.forget_typed_key()
    yield
    ai_key.forget_typed_key()


# Class attributes `install_instagram_ai_hooks` rewrites for the whole process. A test that
# installed the hooks left them installed: the interaction-engine tests collected after it ran
# the AI wrapper instead of the engine and made no gesture (13 failures in reverse order, found
# 2026-09-24; the polluter was test_instagram_ai_hooks.py).
_AI_HOOKED_ATTRIBUTES = (
    ("taktik.core.social_media.instagram.workflows.automation.post_url.workflow",
     "PostUrlBusiness", "in_thread_reply_writer"),
    ("taktik.core.social_media.instagram.services.comment.action",
     "CommentAction", "comment_on_post"),
    ("taktik.core.social_media.instagram.actions.base.base_business.interaction_engine",
     "InteractionEngineMixin", "_perform_interactions_on_profile"),
    ("taktik.core.social_media.instagram.services.like.orchestration",
     "LikeOrchestration", "like_current_post"),
    ("taktik.core.social_media.instagram.services.like.orchestration",
     "LikeOrchestration", "judge_post_before_comment"),
)


@pytest.fixture(autouse=True)
def _ai_hooks_never_outlive_their_test():
    """Put back, after each test, the methods the Instagram AI hooks replace."""
    import importlib

    missing = object()
    saved = []
    for module_name, class_name, attribute in _AI_HOOKED_ATTRIBUTES:
        owner = getattr(importlib.import_module(module_name), class_name)
        saved.append((owner, attribute, owner.__dict__.get(attribute, missing)))
    yield
    for owner, attribute, value in saved:
        if value is missing:
            if attribute in owner.__dict__:
                delattr(owner, attribute)
        else:
            setattr(owner, attribute, value)


@pytest.fixture
def feed_judge_keeps_every_post():
    """The first lock keeps every post of the home feed. The Feed likes and comments only a post it judged
    (`post_needs_decision(in_feed=True)`): its tests about other rules (budgets, counts, stops, blocks) run
    with this judge, put back after the test by `_ai_hooks_never_outlive_their_test`. Returns the authors
    judged, in order."""
    from taktik.core.social_media.instagram.services.comment.prepared import PreparedComment
    from taktik.core.social_media.instagram.services.like.orchestration import LikeOrchestration

    judged = []

    def judge(_host, username):
        judged.append(username)
        return PreparedComment(username=username, author=username)

    LikeOrchestration.judge_post_before_comment = staticmethod(judge)
    return judged


# A test double that outlives its test. `monkeypatch.setattr("a.b.name", fake)` puts back what it
# found, but a module imported for the first time WHILE `a.b.name` is patched copies the fake
# (`from a.b import name`) and keeps it for the rest of the session: the one-path rigs left the
# AI factory of three bridges and a device connection bound to their doubles, and 12 contract
# tests collected after them ran on those doubles. Checked after every test, once its fixtures
# are torn down: the modules the test imported first (the only ones that can capture a patch),
# and, in every module that holds them, the two functions of the AI factory.
_TESTS_ROOT = os.path.join(_CORE_ROOT, "tests") + os.sep
_AI_FACTORY_NAMES = ("build_ai_service", "create_ai_service")

from taktik.core.ai import factory as _ai_factory  # noqa: E402 - after the guard

_REAL_AI_FACTORY = {name: getattr(_ai_factory, name) for name in _AI_FACTORY_NAMES}


def _defined_in_tests(value) -> bool:
    function = getattr(value, "__func__", value)
    code = getattr(function, "__code__", None)
    if code is not None:
        return os.path.abspath(code.co_filename).startswith(_TESTS_ROOT)
    if isinstance(value, type):
        module = sys.modules.get(value.__module__)
        return os.path.abspath(getattr(module, "__file__", "") or "").startswith(_TESTS_ROOT)
    return False


def _is_product_module(name: str) -> bool:
    return name.split(".", 1)[0] in ("taktik", "bridges")


#: Product modules holding an AI factory function, noted once as they appear: scanning every
#: module after every test slowed the suite by about 40 %.
_AI_FACTORY_HOLDERS: dict = {}
_MODULES_SEEN: set = set()


def _note_ai_factory_holders() -> None:
    unseen = set(sys.modules) - _MODULES_SEEN
    _MODULES_SEEN.update(unseen)
    for name in unseen:
        module = sys.modules.get(name)
        if module is not None and _is_product_module(name) \
                and any(attribute in vars(module) for attribute in _AI_FACTORY_NAMES):
            _AI_FACTORY_HOLDERS[name] = module


def _doubles_left_behind(new_modules) -> list:
    """What product modules still hold from tests; an AI factory function is put back as well."""
    leaks = {}
    for name in sorted(new_modules):
        module = sys.modules.get(name)
        if module is None or not _is_product_module(name):
            continue
        for attribute, value in list(vars(module).items()):
            if _defined_in_tests(value):
                leaks[f"{name}.{attribute}"] = repr(value)
            elif isinstance(value, type) and value.__module__ == name:
                for member, inner in list(vars(value).items()):
                    if _defined_in_tests(inner):
                        leaks[f"{name}.{attribute}.{member}"] = repr(inner)
    for name, module in _AI_FACTORY_HOLDERS.items():
        for attribute in _AI_FACTORY_NAMES:
            value = vars(module).get(attribute)
            if value is not None and value is not _REAL_AI_FACTORY[attribute]:
                leaks[f"{name}.{attribute}"] = f"{value!r} (not the AI factory's, put back)"
                setattr(module, attribute, _REAL_AI_FACTORY[attribute])
    return [f"{where} = {what}" for where, what in leaks.items()]


_MODULES_BEFORE = pytest.StashKey[frozenset]()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item):
    item.stash[_MODULES_BEFORE] = frozenset(sys.modules)
    yield


def _report_doubles_left_behind(item, call, report) -> None:
    """Called once the teardown has run: every fixture, monkeypatch included, is undone."""
    if call.when != "teardown" or _MODULES_BEFORE not in item.stash:
        return
    _note_ai_factory_holders()
    leaks = _doubles_left_behind(set(sys.modules) - item.stash[_MODULES_BEFORE])
    if leaks:
        report.outcome = "failed"
        report.longrepr = (
            "test doubles outlive this test (import the module that copies a name BEFORE "
            "patching that name, then patch it there too):\n  " + "\n  ".join(leaks)
        )


@pytest.fixture
def tmp_db_path(tmp_path: pathlib.Path) -> str:
    """Return a path to a fresh temporary SQLite file (deleted after test)."""
    return str(tmp_path / "taktik_test.db")


@pytest.fixture
def db(tmp_db_path: str) -> LocalDatabaseService:
    """Return a fully-initialised LocalDatabaseService backed by a temp DB.

    The service is closed automatically after the test.
    """
    svc = LocalDatabaseService(db_path=tmp_db_path)
    yield svc
    svc.close()


@pytest.fixture
def conn(tmp_db_path: str):
    """Return a raw sqlite3 connection with schema + migrations applied.

    Useful for tests that want direct SQL access without the service layer.
    """
    import sqlite3

    con = sqlite3.connect(tmp_db_path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    create_schema(con)
    run_migrations(con)
    yield con
    con.close()
