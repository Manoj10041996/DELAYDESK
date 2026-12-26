"""Keep the answer key out of the agent's reach (BACKLOG.md, project-wide rules).

Once block_eval() has run, nothing in this process can open or list anything under eval/, whichever tool or library tries: Python
reports every file, folder and SQLite access to the hook below before it happens. The scorer is a separate process."""
from __future__ import annotations

import os
import sys
import urllib.parse

from starter.sources import ATTACH, INBOX, ROOT

_WATCHED = {"open", "os.listdir", "os.scandir", "sqlite3.connect"}
_installed = False


def _real(path) -> str:
    return os.path.normcase(os.path.realpath(path))


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder + os.sep)


def block_eval() -> None:
    """Block eval/ until this process ends. The configured inbox and attachment folders stay readable, even inside it."""
    global _installed
    if _installed:
        return
    blocked = _real(os.path.join(ROOT, "eval"))
    allowed = [folder for folder in map(_real, (INBOX, ATTACH)) if folder != blocked and _inside(folder, blocked)]

    def hook(event: str, args: tuple) -> None:
        if event not in _WATCHED:
            return
        target = args[0] if args else None
        if target is None:
            target = "."  # os.listdir() without a path
        if not isinstance(target, (str, bytes, os.PathLike)):
            return  # an open file descriptor: getting it already passed this check
        path = os.fsdecode(target)
        if event == "sqlite3.connect" and path.startswith("file:"):
            path = urllib.parse.unquote(path[len("file:"):].split("?")[0])
            if os.name == "nt" and path.startswith("/"):
                path = path.lstrip("/")  # file:///C:/...
        try:
            real = _real(path)
        except (OSError, ValueError):
            return  # not a usable path, so the access itself fails
        if _inside(real, blocked) and not any(_inside(real, folder) for folder in allowed):
            raise PermissionError("eval/ is off limits to the agent")

    sys.addaudithook(hook)
    _installed = True
