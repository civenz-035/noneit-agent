import asyncio
from typing import AsyncIterator, Dict, Any, List

from app.providers.base import ToolCall, recover_truncated_tool_json
from app.providers.bedrock_mantle import BedrockMantleProvider


class ChunkStreamProvider(BedrockMantleProvider):
    default_model = "deepseek.v3.1"

    def __init__(self, chunks: List[Dict[str, Any]]):
        self._chunks = chunks

    async def chat_stream(
        self,
        messages: List[Dict[str, str]],
        model: str = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs,
    ) -> AsyncIterator[Dict[str, Any]]:
        for chunk in self._chunks:
            yield chunk


def tool_chunk(arguments: str, index: int = 0, finish_reason: str = None):
    choice = {
        "index": 0,
        "delta": {
            "tool_calls": [{
                "index": index,
                "id": f"call_{index}",
                "function": {"name": "write_file", "arguments": arguments},
            }]
        },
    }
    if finish_reason:
        choice["finish_reason"] = finish_reason
    return {"choices": [choice]}


def test_multi_chunk_tool_arguments_keep_final_frame_arguments():
    provider = ChunkStreamProvider([
        tool_chunk('{"path": "a.txt",'),
        tool_chunk(' "content": "hi"}', finish_reason="tool_calls"),
    ])

    response = asyncio.run(provider.complete_stream(
        messages=[{"role": "user", "content": "write"}],
        tools=[{"type": "function", "function": {"name": "write_file"}}],
    ))

    assert len(response.message.tool_calls) == 1
    call = response.message.tool_calls[0]
    assert call.arguments == {"path": "a.txt", "content": "hi"}


def test_missing_trailing_object_brace_is_repaired():
    recovered = recover_truncated_tool_json(
        '{"path": "a.txt", "content": "hi"'
    )
    assert recovered == {"path": "a.txt", "content": "hi"}


def test_missing_object_and_array_delimiters_are_repaired():
    recovered = recover_truncated_tool_json(
        '{"path": "a.txt", "items": ["a", "b"'
    )
    assert recovered == {"path": "a.txt", "items": ["a", "b"]}


def test_broken_mid_string_json_is_not_repaired():
    raw = '{"path": "a.txt, "content": "hi"}'
    assert recover_truncated_tool_json(raw) is None
    call = ToolCall.from_openai_tool_call({
        "id": "call_1",
        "function": {"name": "write_file", "arguments": raw},
    })
    assert call.arguments == {"_raw_invalid_json": raw}
