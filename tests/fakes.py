"""A fake OpenRouter (OpenAI-style) client, so tests never call the real API or spend money."""

import json
from types import SimpleNamespace


def reply(answer: str, citations: list | None = None, raw: str | None = None):
    content = raw if raw is not None else json.dumps({"answer": answer, "citations": citations or []})
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")]
    )


class FakeCompletions:
    def __init__(self, response):
        self.response = response
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class FakeClient:
    def __init__(self, response=None):
        self.completions = FakeCompletions(response or reply("Check-in is from 16:00."))
        self.chat = SimpleNamespace(completions=self.completions)
