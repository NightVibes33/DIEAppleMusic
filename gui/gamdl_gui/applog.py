"""The app's log file: Qt messages, Python errors, engine events and playback.

Written to <cache>/logs/app-<date>-<time>-<pid>.log (%LOCALAPPDATA%\\死ねアップル\\logs,
or Data\\Cache\\logs in the portable version), one file per session; the ten
newest sessions are kept. Nothing personal is logged: no cookies, tokens or passwords.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
import threading
from pathlib import Path

log = logging.getLogger("app")


def log_dir() -> Path:
    from .paths import cache_dir

    return cache_dir() / "logs"


def setup() -> Path:
    """Start logging to the file; returns its path."""
    import os
    import time

    folder = log_dir()
    folder.mkdir(parents=True, exist_ok=True)
    # One file per session, so two copies of the app never write to the same
    # file; the ten newest sessions are kept.
    old = sorted(folder.glob("app-*.log"), key=lambda p: p.stat().st_mtime)
    for stale in old[:-9]:
        try:
            stale.unlink()
        except OSError:
            pass
    path = folder / time.strftime(f"app-%Y%m%d-%H%M%S-{os.getpid()}.log")
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=2_000_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    # Libraries that are chatty at INFO stay at WARNING.
    for name in ("httpx", "httpcore", "asyncio", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)

    from . import APP_NAME, __version__

    import platform

    log.info("──── %s %s starting · Windows %s · Python %s", APP_NAME, __version__, platform.version(), platform.python_version())

    def excepthook(kind, value, tb):
        log.critical("Unhandled error", exc_info=(kind, value, tb))
        sys.__excepthook__(kind, value, tb)

    def thread_excepthook(args):
        log.critical("Unhandled error in thread %s", args.thread.name if args.thread else "?",
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = excepthook
    threading.excepthook = thread_excepthook
    logging.captureWarnings(True)
    return path


_QT_LEVELS = {0: logging.DEBUG, 1: logging.WARNING, 2: logging.ERROR, 3: logging.CRITICAL, 4: logging.INFO}
_qt = logging.getLogger("qt")


def qt_message(mode, context, message) -> None:
    """Qt message handler: everything from warnings up, plus Qt Multimedia info."""
    level = _QT_LEVELS.get(getattr(mode, "value", mode), logging.INFO)
    category = getattr(context, "category", "") or ""
    if level < logging.WARNING and not category.startswith("qt.multimedia"):
        if "--debug" not in sys.argv:
            return
    where = f" ({context.file}:{context.line})" if getattr(context, "file", None) else ""
    _qt.log(level, "%s%s%s", f"[{category}] " if category and category != "default" else "", message, where)
    if "--debug" in sys.argv or level >= logging.WARNING:
        print(f"[qt] {message}", file=sys.stderr, flush=True)
