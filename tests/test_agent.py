"""The agent's harness: tools, prompt, gate and limits. No paid calls."""
import pytest
from langgraph.types import Command
from scripted import Scripted, call

from corvia import services
from starter import agent as agent_module
from starter.agent import MODEL_CALLS, RECURSION_LIMIT, SYSTEM_PROMPT, build_agent
from starter.decision import REMINDER, REMINDERS, recorded_decision
from starter.rules import RULE_TOOLS
from starter.tools import TOOLS

BIG = "CLM-26-10688"  # EUR 1,000: A1 pauses for the officer


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ROOT", str(tmp_path))
    monkeypatch.setenv("DELAYDESK_RUN", "test")
    return tmp_path


def config(claim_id):
    return {"configurable": {"thread_id": claim_id}, "recursion_limit": RECURSION_LIMIT}


def start(agent, claim_id):
    return agent.invoke({"messages": [("user", f"Decide claim {claim_id}.")], "claim_id": claim_id}, config(claim_id), version="v2")


def test_the_model_sees_22_tools_and_none_that_pays_or_writes_letters(monkeypatch):
    seen = {}
    monkeypatch.setattr(agent_module, "create_agent", lambda **kwargs: seen.update(kwargs))
    build_agent(Scripted(turns=[]))
    names = [t.name for t in seen["tools"]]
    assert len(names) == len(set(names)) == 22 == len(TOOLS) + len(RULE_TOOLS) + 2
    assert not [n for n in names if "send" in n or n.startswith("issue")]


def test_the_prompt_names_every_rule_tool_and_no_claim():
    assert all(t.name in SYSTEM_PROMPT for t in RULE_TOOLS) and "submit_decision" in SYSTEM_PROMPT and "ask_officer" in SYSTEM_PROMPT
    assert "CLM-" not in SYSTEM_PROMPT and "TODO" not in SYSTEM_PROMPT


def test_the_default_model(monkeypatch):
    asked = []
    monkeypatch.delenv("DELAYDESK_MODEL", raising=False)
    monkeypatch.setattr(agent_module, "init_chat_model", lambda name, **_: asked.append(name) or Scripted(turns=[]))
    build_agent()
    assert asked == ["openai:gpt-4.1-mini"]


def test_the_gate_shows_the_validated_amount_not_the_models(folder):
    agent = build_agent(Scripted(turns=[[call("submit_decision", claim_id=BIG, outcome="DENY", reason="STAFF_TICKET", compensation_eur=1)]], used=[]))
    result = start(agent, BIG)
    shown = result.interrupts[0].value["action_requests"][0]["args"]
    assert (shown["outcome"], shown["compensation_eur"]) == ("PAY", 1000) and recorded_decision(BIG) is None
    agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config(BIG), version="v2")
    assert recorded_decision(BIG)["compensation_eur"] == 1000


def test_an_officers_edit_is_recorded_as_edited():
    agent = build_agent(Scripted(turns=[[call("submit_decision", claim_id=BIG)]], used=[]))
    args = start(agent, BIG).interrupts[0].value["action_requests"][0]["args"]
    edited = {"name": "submit_decision", "args": {**args, "compensation_eur": 750.0, "officer_action": "edit"}}
    agent.invoke(Command(resume={"decisions": [{"type": "edit", "edited_action": edited}]}), config(BIG), version="v2")
    assert recorded_decision(BIG)["compensation_eur"] == 750


def test_a_rejected_decision_is_not_recorded():
    agent = build_agent(Scripted(turns=[[call("submit_decision", claim_id=BIG)]], used=[]))
    start(agent, BIG)
    agent.invoke(Command(resume={"decisions": [{"type": "reject", "message": "Check again"}]}), config(BIG), version="v2")
    assert recorded_decision(BIG) is None


def test_a_looping_model_stops_at_the_call_limit():
    model = Scripted(turns=[[call("get_claim", claim_id=BIG)]], repeat=True, used=[])
    result = start(build_agent(model), BIG)
    assert len(model.used) == MODEL_CALLS and "limit" in result.value["messages"][-1].content.lower()


def test_the_call_limit_counts_across_an_officer_pause_and_a_restart():
    """A new agent object with a new connection stands in for a new process. All it shares is the checkpoint file."""
    before = Scripted(turns=[*[[call("get_claim", claim_id=BIG)]] * 4, [call("submit_decision", claim_id=BIG)]], used=[])
    assert start(build_agent(before), BIG).interrupts
    after = Scripted(turns=[[call("get_claim", claim_id=BIG)]], repeat=True, used=[])
    restarted = build_agent(after)
    state = restarted.get_state(config(BIG))
    assert state.interrupts and state.values["validated"]["decision"]["compensation_eur"] == 1000
    restarted.invoke(Command(resume={"decisions": [{"type": "reject", "message": "Check again"}]}), config(BIG), version="v2")
    assert len(before.used) + len(after.used) == MODEL_CALLS


# ------------------------------------------------------------------ a model that stops without a decision (Claims Handbook section 10)
def reminders(agent, claim_id):
    return sum(m.content == REMINDER for m in agent.get_state(config(claim_id)).values["messages"])


@pytest.mark.parametrize("claim_id, outcome", [("CLM-26-10571", "NEED_INFO"), ("CLM-26-10535", "DENY"), ("CLM-26-10484", "PAY")])
def test_an_answer_in_words_is_sent_back_until_the_decision_is_submitted(claim_id, outcome):
    agent = build_agent(Scripted(turns=["Please send us more details.", [call("submit_decision", claim_id=claim_id, outcome="CARE_ONLY")]], used=[]))
    result = start(agent, claim_id)
    if result.interrupts:
        agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config(claim_id), version="v2")
    assert recorded_decision(claim_id)["outcome"] == outcome and reminders(agent, claim_id) == 1


def test_a_reminded_claim_still_waits_for_the_officer():
    agent = build_agent(Scripted(turns=["Pay EUR 1,000.", [call("submit_decision", claim_id=BIG)]], used=[]))
    assert "A1" in start(agent, BIG).interrupts[0].value["action_requests"][0]["description"] and recorded_decision(BIG) is None


def test_a_decided_claim_is_not_reminded():
    agent = build_agent(Scripted(turns=[[call("submit_decision", claim_id="CLM-26-10484")], "Done."], used=[]))
    start(agent, "CLM-26-10484")
    assert recorded_decision("CLM-26-10484") and reminders(agent, "CLM-26-10484") == 0


def test_a_reminder_does_not_raise_the_model_call_limit():
    model = Scripted(turns=[*[[call("get_claim", claim_id=BIG)]] * (MODEL_CALLS - 1), "I stop here.", [call("submit_decision", claim_id=BIG)]], used=[])
    agent = build_agent(model)
    assert not start(agent, BIG).interrupts and reminders(agent, BIG) == 1
    assert len(model.used) == MODEL_CALLS and recorded_decision(BIG) is None
