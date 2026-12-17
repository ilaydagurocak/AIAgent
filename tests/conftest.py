import json
from types import SimpleNamespace

import pytest

from tetkik.config import Settings
from tetkik.data.generator import generate


@pytest.fixture(scope="session")
def settings():
    return Settings(model="fake-model")


@pytest.fixture(scope="session")
def dataset(settings):
    store, labels = generate(48, seed=11, s=settings)  # two alerts per scenario
    return store, {lb.alert_id: lb for lb in labels}


@pytest.fixture(scope="session")
def store(dataset):
    return dataset[0]


@pytest.fixture(scope="session")
def labels(dataset):
    return dataset[1]


def alert_of(labels, scenario):
    return next(a for a, lb in sorted(labels.items()) if lb.scenario == scenario)


class FakeClient:
    """Mimics openai.OpenAI().chat.completions.create with a scripted list of turns.

    Each turn is a list of (tool_name, args) pairs, a plain string (text reply),
    a callable(messages) -> turn, or an Exception to raise.
    """

    def __init__(self, turns):
        self.turns = list(turns)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(kw)
        turn = self.turns.pop(0)
        if callable(turn):
            turn = turn(kw["messages"])
        if isinstance(turn, Exception):
            raise turn
        calls, text = [], ""
        if isinstance(turn, str):
            text = turn
        else:
            for k, (name, args) in enumerate(turn):
                raw = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
                calls.append(SimpleNamespace(id=f"call_{len(self.requests)}_{k}",
                                             function=SimpleNamespace(name=name, arguments=raw)))
        msg = SimpleNamespace(content=text, tool_calls=calls or None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)],
                               usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20))


def last_tool_result(messages, name=None):
    for m in reversed(messages):
        if m["role"] == "tool":
            return json.loads(m["content"])
    return None
