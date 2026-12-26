"""Keep architecture/index.html a complete and working entry point to the diagrams."""
import re
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "architecture"
INDEX = (FOLDER / "index.html").read_text(encoding="utf-8")
SOURCE = (FOLDER / "ToolInventory.drawio.html").read_text(encoding="utf-8")
TARGETS = {t.split("#")[0] for t in re.findall(r'(?:href|src)="([^"]+)"', INDEX)} - {""}


def test_every_link_opens_a_file():
    assert [t for t in TARGETS if not (FOLDER / t).is_file()] == []


def test_every_architecture_file_is_reachable():
    files = {p.relative_to(FOLDER).as_posix() for p in FOLDER.rglob("*") if p.is_file()}
    assert files - {"index.html"} - TARGETS == set()


def test_every_page_of_the_current_diagram_is_shown():
    shown = re.findall(r'<iframe[^>]*src="ToolInventory\.drawio\.html#page=(\d+)"', INDEX)
    pages = SOURCE.count("&lt;diagram ")
    assert pages and shown == [str(n) for n in range(1, pages + 1)]
    assert "location.hash" in SOURCE, "the page selector is missing, so every frame would show the same page"
