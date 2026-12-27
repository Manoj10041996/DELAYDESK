"""A chat model that follows a script, so the agent can be tested without a paid call."""
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from starter.case import Case


class Unanswered(Case):
    """A claim whose officer was asked, and had nothing to add, about every question on these topics."""

    def __init__(self, claim_id, topics):
        super().__init__(claim_id)
        self.topics = topics

    def ask(self, topic, question, **options):
        if topic in self.topics:
            self.answers[question] = None
        return super().ask(topic, question, **options)


def call(name, **args):
    return {"name": name, "args": args}


class Scripted(BaseChatModel):
    """Each turn is a list of tool calls, a text or an exception. The last turn repeats when repeat is set."""
    turns: list
    repeat: bool = False
    used: list = []

    @property
    def _llm_type(self):
        return "scripted"

    def bind_tools(self, tools, **_):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **_):
        n = len(self.used)
        self.used.append(messages)
        turn = self.turns[min(n, len(self.turns) - 1)] if self.repeat else (self.turns[n] if n < len(self.turns) else "Done.")
        if isinstance(turn, BaseException):
            raise turn
        if isinstance(turn, str):
            message = AIMessage(turn)
        else:
            message = AIMessage("", tool_calls=[{**c, "id": f"call-{n}-{i}", "type": "tool_call"} for i, c in enumerate(turn)])
        return ChatResult(generations=[ChatGeneration(message=message)])
