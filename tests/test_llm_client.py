import json
import pytest
from utils.llm_client import LLMClient


def test_llm_client_json_output():
    client = LLMClient()
    prompt = "Return a JSON object with key 'test' and value 'ok'. Only JSON, no other text."
    result, usage = client.call(prompt, response_format="json_object")
    data = json.loads(result)
    assert data["test"] == "ok"
    assert "total_tokens" in usage


def test_llm_client_text_output():
    client = LLMClient()
    prompt = "Reply with exactly the word: hello"
    result, usage = client.call(prompt)
    assert "hello" in result.lower()
    assert "total_tokens" in usage
