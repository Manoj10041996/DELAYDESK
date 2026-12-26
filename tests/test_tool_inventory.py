"""Epic 2 is complete when the agent has exactly the 16 approved facts tools."""
from pathlib import Path

import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool

from starter.tools import TOOLS

EPIC_2 = {
    "get_claim", "read_attachment", "find_booking", "get_flight", "get_inbound_flight", "check_atfm", "get_metar", "search_occ_log",
    "check_payment_history", "search_policy", "calculate_delay_minutes", "great_circle_km", "calculate_compensation_band",
    "calculate_care_cap", "fx_rate", "validate_payout_details",
}
DIAGRAM = Path(__file__).resolve().parents[1] / "architecture" / "ToolInventory.drawio.html"


def test_every_epic_2_tool_is_registered_once():
    names = [t.name for t in TOOLS]
    assert len(names) == len(set(names)) == 16
    assert set(names) == EPIC_2


def test_every_tool_is_in_the_approved_inventory():
    page = DIAGRAM.read_text(encoding="utf-8")
    assert [name for name in EPIC_2 if f"{name}()" not in page] == []


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.name)
def test_every_tool_can_be_described_to_the_model(tool):
    schema = convert_to_openai_tool(tool)["function"]
    assert schema["description"] and len(schema["description"]) <= 1024
    assert schema["parameters"]["properties"]
