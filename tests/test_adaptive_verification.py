import asyncio
from types import SimpleNamespace

import pytest

from skydive_agent.agent.reflector import PostActionReflector
from skydive_agent.config import LLMConfig
from skydive_agent.llm.client import UnifiedDualModeLLM


class Memory:
    def __init__(self):
        self.replies = []

    def append_user(self, *args, **kwargs):
        return False

    def messages(self):
        return [{"role": "user", "content": "screenshot attached"}]

    def record_usage(self, usage):
        pass

    def append_assistant(self, reply, **kwargs):
        self.replies.append(reply)


@pytest.mark.parametrize("fast_result,expected", [
    ('{"task_completed":true,"should_continue":false,"next_action_plan":""}', [True]),
    ('{"task_completed":false,"should_continue":true,"next_action_plan":"inspect"}', [True, False]),
    ("invalid", [True, False]),
])
def test_fast_visual_check_falls_back_on_uncertainty(fast_result, expected):
    calls = []

    class LLM:
        async def reflect_low_thinking(self, messages, *, fast=False):
            calls.append(fast)
            return SimpleNamespace(
                content=fast_result if fast else '{"task_completed":true,"should_continue":false,"next_action_plan":""}',
                reasoning_content="", elapsed_ms=1, usage={},
            )

    memory = Memory()
    report = asyncio.run(PostActionReflector(LLM()).evaluate(
        goal="click", step=1, action_results=[], memory=memory,
        post_action_frame=None, history_path="history", fast=True,
    ))
    assert calls == expected
    assert report.decision.task_completed
    assert len(memory.replies) == 1


def test_default_reflection_still_uses_thinking():
    calls = []

    class LLM:
        async def reflect_low_thinking(self, messages, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(content='{"task_completed":true,"should_continue":false,"next_action_plan":""}',
                                   reasoning_content="", elapsed_ms=1, usage={})

    asyncio.run(PostActionReflector(LLM()).evaluate(
        goal="test", step=1, action_results=[], memory=Memory(),
        post_action_frame=None, history_path="history",
    ))
    assert calls == [{}]


def test_qwen_fast_and_slow_payloads_are_distinct():
    llm = UnifiedDualModeLLM(LLMConfig(dialect="qwen3"))
    messages = [{"role": "user", "content": "check"}]
    assert llm.build_fast_action_payload(messages)["chat_template_kwargs"]["enable_thinking"] is False
    assert llm.build_low_reflect_payload(messages)["chat_template_kwargs"]["enable_thinking"] is True
