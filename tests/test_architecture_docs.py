"""Keep architecture/README.md a complete and working entry point to the diagrams."""
import re
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "architecture"
LINKS = set(re.findall(r"\]\(([^)#]+)\)", (FOLDER / "README.md").read_text(encoding="utf-8")))


def test_every_link_opens_a_file():
    assert LINKS
    assert [link for link in LINKS if not (FOLDER / link).is_file()] == []


def test_every_architecture_file_is_listed():
    files = {p.relative_to(FOLDER).as_posix() for p in FOLDER.rglob("*") if p.is_file()}
    assert files - {"README.md"} - LINKS == set()
