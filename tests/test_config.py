"""The two commands read the .env file in the project root, and a variable set in the terminal wins over it.

The commands run for real, in a copy of the code with its own .env. The keys are made up and the inbox is empty, so no model is called."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KEY = "made-up-key-from-the-file"
SETTINGS = ("OPENAI_API_KEY", "DELAYDESK_RUN", "DELAYDESK_MODEL", "DELAYDESK_INBOX", "DELAYDESK_ATTACHMENTS")
COMMANDS = ["run_batch", "officer_console"]


class Project:
    def __init__(self, root):
        self.root, self.inbox = root, root / "inbox"
        for package in ("starter", "corvia", "harness"):
            shutil.copytree(ROOT / package, root / package, ignore=shutil.ignore_patterns("__pycache__"))
        self.inbox.mkdir()
        (root / "runs/final").mkdir(parents=True)
        (root / "runs/final/ledger.jsonl").write_text("finished\n", encoding="utf-8")

    def env_file(self, *lines, encoding="utf-8"):
        (self.root / ".env").write_text("\n".join([*lines, f"DELAYDESK_INBOX={self.inbox.as_posix()}"]) + "\n", encoding=encoding)

    def python(self, *args, **terminal):
        clean = {k: v for k, v in os.environ.items() if k not in SETTINGS}
        return subprocess.run([sys.executable, *args], cwd=self.root, capture_output=True, text=True, timeout=90, env={**clean, **terminal})

    def run(self, command, **terminal):
        result = self.python("-m", f"starter.{command}", **terminal)
        assert KEY not in result.stdout + result.stderr
        return result

    def used(self):
        """The run folders that hold a checkpoint database. The finished run must never change."""
        assert [p.name for p in (self.root / "runs/final").iterdir()] == ["ledger.jsonl"]
        assert (self.root / "runs/final/ledger.jsonl").read_text(encoding="utf-8") == "finished\n"
        return sorted(p.parent.name for p in (self.root / "runs").rglob("checkpoints.sqlite"))


@pytest.fixture
def project(tmp_path):
    return Project(tmp_path)


@pytest.mark.parametrize("command", COMMANDS)
def test_a_command_needs_nothing_but_the_file(project, command):
    project.env_file(f"OPENAI_API_KEY={KEY}", "DELAYDESK_RUN=demo")
    result = project.run(command)
    assert result.returncode == 0, result.stderr
    assert "Run folder: runs/demo" in result.stdout and project.used() == ["demo"]
    assert ("0 of 0 claims decided" if command == "run_batch" else "Waiting for an officer: none") in result.stdout


@pytest.mark.parametrize("command", COMMANDS)
def test_the_terminal_chooses_another_run_folder(project, command):
    project.env_file(f"OPENAI_API_KEY={KEY}", "DELAYDESK_RUN=demo")
    result = project.run(command, DELAYDESK_RUN="evaluation")
    assert result.returncode == 0, result.stderr
    assert "Run folder: runs/evaluation" in result.stdout and project.used() == ["evaluation"]


@pytest.mark.parametrize("line", ["", "DELAYDESK_RUN="])
def test_without_a_run_name_the_folder_is_dev(project, line):
    """An empty name would otherwise put the files directly in runs/, next to every run."""
    project.env_file(f"OPENAI_API_KEY={KEY}", line)
    result = project.run("officer_console")
    assert result.returncode == 0, result.stderr
    assert project.used() == ["dev"]


SHOW = "from starter.config import load_config; load_config(); import os; print(os.environ['OPENAI_API_KEY'], os.environ['DELAYDESK_RUN'])"


def test_each_variable_is_overridden_on_its_own(project):
    project.env_file("OPENAI_API_KEY=file-key", "DELAYDESK_RUN=file-run")
    assert project.python("-c", SHOW).stdout.split()[-2:] == ["file-key", "file-run"]
    assert project.python("-c", SHOW, OPENAI_API_KEY="terminal-key").stdout.split()[-2:] == ["terminal-key", "file-run"]
    assert project.python("-c", SHOW, DELAYDESK_RUN="terminal-run").stdout.split()[-2:] == ["file-key", "terminal-run"]


def test_a_file_saved_by_windows_powershell_is_read(project):
    """PowerShell 5.1 starts a UTF-8 file with a byte order mark, which would become part of the first name."""
    project.env_file("OPENAI_API_KEY=file-key", "DELAYDESK_RUN=file-run", encoding="utf-8-sig")
    assert project.python("-c", SHOW).stdout.split()[-2:] == ["file-key", "file-run"]


def test_no_file_is_needed(project):
    result = project.run("run_batch", OPENAI_API_KEY="made-up", DELAYDESK_RUN="mentor", DELAYDESK_INBOX=str(project.inbox))
    assert result.returncode == 0, result.stderr
    assert project.used() == ["mentor"]


def test_importing_the_commands_does_not_read_the_file(project):
    """The tests import them. A real key must not reach the tests, which could then call a paid model."""
    project.env_file(f"OPENAI_API_KEY={KEY}", "DELAYDESK_RUN=demo")
    result = project.python("-c", "import os, starter.run_batch, starter.officer_console; print('OPENAI_API_KEY' in os.environ, 'DELAYDESK_RUN' in os.environ)")
    assert result.stdout.split() == ["False", "False"], result.stderr


def test_git_ignores_the_file():
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    assert git("check-ignore", "--no-index", ".env").stdout.strip() == ".env"
    assert git("ls-files", ".env").stdout == ""
