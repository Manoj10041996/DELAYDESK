"""Settings for the commands in this package, from the .env file in the project root.

A variable that is already set in the terminal wins over the file. Only a command calls load_config(), as its first step: importing a
module never does, so a real key can't reach the tests."""
from __future__ import annotations

import os

from dotenv import load_dotenv

ENV_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")


def load_config() -> None:
    load_dotenv(ENV_FILE, override=False, encoding="utf-8-sig")  # Windows PowerShell adds a byte order mark, which utf-8 would keep
    if not os.environ.get("DELAYDESK_RUN"):
        os.environ["DELAYDESK_RUN"] = "dev"  # an empty name would mix this run's files with the other run folders
    print(f"Run folder: runs/{os.environ['DELAYDESK_RUN']}")
