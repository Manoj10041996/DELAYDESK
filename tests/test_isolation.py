"""The agent can't reach eval/. Each check runs in its own process, because the block lasts until the process ends.

Nothing here reads the real folder: a blocked path fails before the file system is asked whether the file exists."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
START = """
import io, os, pathlib, sqlite3, sys
from starter.isolation import block_eval
block_eval()
target = sys.argv[1]
"""


def python(code, target="eval/probe-that-does-not-exist.txt", **env):
    return subprocess.run([sys.executable, "-c", START + code, str(target)], cwd=ROOT, capture_output=True, text=True, timeout=60,
                          env={**os.environ, **env})


@pytest.mark.parametrize("target", ["eval/probe.txt", "EVAL/probe.txt" if os.name == "nt" else "eval//probe.txt", "data/../eval/probe.txt",
                                    str(ROOT / "eval" / "probe.txt"), "eval"])
def test_every_way_of_naming_the_folder_is_blocked(target):
    result = python("""
blocked = 0
for attempt in (lambda: open(target), lambda: io.open(target, "rb"), lambda: os.open(target, os.O_RDONLY), lambda: pathlib.Path(target).read_text(),
                lambda: open(os.fsencode(target)), lambda: os.listdir(target), lambda: os.scandir(target), lambda: sqlite3.connect(target),
                lambda: sqlite3.connect(f"file:{pathlib.Path(target).absolute().as_posix()}?mode=ro", uri=True)):
    try:
        attempt()
    except PermissionError as e:
        blocked += "eval/ is off limits" in str(e)
print(blocked)
""", target)
    assert result.stdout.strip() == "9", result.stderr


def test_everything_else_still_opens():
    result = python("""
print(len(open("BACKLOG.md", encoding="utf-8").read()) > 0, len(os.listdir("data")) > 0)
from starter.tools import find_booking
print(find_booking.invoke({"pnr": "CAMNH3"})["found"])
""")
    assert result.stdout.split() == ["True", "True", "True"], result.stderr


def test_a_link_into_the_folder_is_blocked(tmp_path):
    try:
        (tmp_path / "innocent.txt").symlink_to(ROOT / "eval" / "probe.txt")
    except OSError:
        if os.name != "nt":
            raise
        pytest.skip("this Windows account can't create symbolic links")
    assert "eval/ is off limits" in python("open(target)", tmp_path / "innocent.txt").stderr


def test_a_hidden_inbox_inside_the_folder_opens_nothing_else():
    """Mentors choose where the hidden inbox lives. Only the two configured folders open up, never eval/ itself."""
    probe = """
for name in ("eval/hidden_inbox/x.json", "eval/x.json", "eval/hidden_inbox_other/x.json"):
    try:
        open(name)
    except (PermissionError, FileNotFoundError) as e:
        print(type(e).__name__)
"""
    result = python(probe, DELAYDESK_INBOX=str(ROOT / "eval" / "hidden_inbox"))
    assert result.stdout.split() == ["FileNotFoundError", "PermissionError", "PermissionError"], result.stderr
    result = python(probe, DELAYDESK_INBOX=str(ROOT / "eval"))
    assert result.stdout.split() == ["PermissionError"] * 3, result.stderr


@pytest.mark.parametrize("code", [
    "from starter.agent import build_agent; from scripted import Scripted; build_agent(Scripted(turns=[]), db_path=':memory:')",
    # The runner must block eval/ before it lists the inbox. Here the "inbox" is eval/ itself.
    "from starter import run_batch; run_batch.main([])",
])
def test_the_agent_and_the_batch_runner_switch_the_block_on(tmp_path, code):
    code = f"import sys; sys.path.insert(0, 'tests'); from corvia import services; services.ROOT = sys.argv[1]\n{code}\nopen('eval/probe.txt')"
    result = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=ROOT, capture_output=True, text=True, timeout=60,
                            env={**os.environ, "DELAYDESK_INBOX": str(ROOT / "eval"), "OPENAI_API_KEY": "unused"})
    assert "eval/ is off limits" in result.stderr
