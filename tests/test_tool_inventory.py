"""The agent has exactly the approved tools: 16 facts tools (Epic 2), four rule checks and submit_decision (Epic 3), ask_officer (Epic 4)."""
from pathlib import Path

import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool

from starter.decision import ask_officer, submit_decision
from starter.rules import RULE_TOOLS
from starter.tools import TOOLS

EPIC_2 = {
    "get_claim", "read_attachment", "find_booking", "get_flight", "get_inbound_flight", "check_atfm", "get_metar", "search_occ_log",
    "check_payment_history", "search_policy", "calculate_delay_minutes", "great_circle_km", "calculate_compensation_band",
    "calculate_care_cap", "fx_rate", "validate_payout_details",
}
EPIC_3 = {"validate_claimant_authorization", "evaluate_disruption_cause", "evaluate_compensation_eligibility", "evaluate_care_eligibility"}
DIAGRAM = Path(__file__).resolve().parents[1] / "architecture" / "ToolInventory.drawio.html"


def test_every_epic_2_tool_is_registered_once():
    names = [t.name for t in TOOLS]
    assert len(names) == len(set(names)) == 16
    assert set(names) == EPIC_2


def test_the_four_rule_checks_are_registered():
    assert [t.name for t in RULE_TOOLS] and {t.name for t in RULE_TOOLS} == EPIC_3 and len(RULE_TOOLS) == 4


def test_every_tool_is_in_the_approved_inventory():
    page = DIAGRAM.read_text(encoding="utf-8")
    assert [name for name in EPIC_2 | EPIC_3 | {"submit_decision", "ask_officer"} if f"{name}()" not in page] == []


@pytest.mark.parametrize("tool", [*TOOLS, *RULE_TOOLS, submit_decision, ask_officer], ids=lambda t: t.name)
def test_every_tool_can_be_described_to_the_model(tool):
    schema = convert_to_openai_tool(tool)["function"]
    assert schema["description"] and len(schema["description"]) <= 1024
    assert schema["parameters"]["properties"]
