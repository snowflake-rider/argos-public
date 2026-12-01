"""Real Qwen-Agent parsing/dispatch with simulated model and web evidence."""
import json
from types import SimpleNamespace

import pytest

from voice_agent import agent
from voice_agent.places import Locality, PlacesError, SearchResult

TOOL_CALL = '<tool_call>{"name":"find_nearby_restaurants","arguments":{}}</tool_call>'
AREA = Locality("서울특별시 종로1가", ("종로1가",))


def evidence(count=5):
    return SearchResult(AREA, [{"id": "S1", "title": "종로1가 식당 소개", "snippet": "종로1가 " + ", ".join(f"검증 식당 {i}" for i in range(1, count + 1)), "url": "https://example.com/restaurants"}])


def selection(count=5):
    return json.dumps({"restaurants": [{"name": f"검증 식당 {i}", "source_id": "S1"} for i in range(1, count + 1)]}, ensure_ascii=False)


def simulated_openai(monkeypatch, responses):
    calls = []
    class Client:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
            self.completions = SimpleNamespace(create=self.create)
            self.configuration = kwargs
        def create(self, **kwargs):
            index = len(calls)
            calls.append({"client": self.configuration, **kwargs})
            if index >= len(responses):
                pytest.fail("Unexpected additional model call")
            content = responses[index]
            if isinstance(content, Exception):
                raise content
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=content))])
    monkeypatch.setattr("qwen_agent.llm.oai.openai.OpenAI", Client)
    return calls


def test_real_agent_calls_web_tool_then_selects_only_evidenced_names(monkeypatch):
    calls = simulated_openai(monkeypatch, [TOOL_CALL, selection()])
    searches = []
    def search(latitude, longitude):
        searches.append((latitude, longitude))
        return evidence()
    monkeypatch.setattr(agent, "search_restaurants", search)
    result = agent.run_agent("근처 식당 다섯 개 찾아줘", 37.123, 127.456)
    assert result["agent_used"] is True
    assert len(result["restaurants"]) == 5
    assert "다섯 곳" in result["answer"] and "웹 검색" in result["answer"]
    assert all(place["name"] in result["answer"] and place["distance_m"] is None for place in result["restaurants"])
    assert searches == [(37.123, 127.456)]
    assert len(calls) == 2
    assert calls[0]["client"] == {"base_url": "http://127.0.0.1:11435/v1", "api_key": "EMPTY"}
    assert calls[0]["max_tokens"] == 384
    assert calls[1]["max_tokens"] == 768 and calls[1]["response_format"] == {"type": "json_object"}


def test_model_text_without_tool_is_not_success(monkeypatch):
    simulated_openai(monkeypatch, ["상상 식당 다섯 곳입니다."])
    monkeypatch.setattr(agent, "search_restaurants", lambda *a: pytest.fail("No tool call"))
    result = agent.run_agent("식당 찾아줘", 37.5, 127)
    assert result["agent_used"] is False and result["restaurants"] == []
    assert "상상 식당" not in result["answer"]


@pytest.mark.parametrize("tool_call", ['<tool_call>{"name":"find_nearby_restaurants","arguments":{"latitude":0,"longitude":0}}</tool_call>', '<tool_call>{"name":"invent_restaurants","arguments":{}}</tool_call>'])
def test_bad_tool_calls_cannot_move_gps_or_start_retry_loop(monkeypatch, tool_call):
    calls = simulated_openai(monkeypatch, [tool_call])
    monkeypatch.setattr(agent, "search_restaurants", lambda *a: pytest.fail("Bad tool call"))
    result = agent.run_agent("식당 찾아줘", 37.5, 127)
    assert result["agent_used"] is False and result["restaurants"] == []
    assert len(calls) == 1


def test_web_failure_is_safe_and_failed(monkeypatch):
    simulated_openai(monkeypatch, [TOOL_CALL])
    def search(*args):
        raise PlacesError("search_unavailable", "웹 검색에 연결하지 못했어요.")
    monkeypatch.setattr(agent, "search_restaurants", search)
    result = agent.run_agent("식당 찾아줘", 37.5, 127)
    assert result == {"answer": "웹 검색에 연결하지 못했어요.", "restaurants": [], "agent_used": False}


@pytest.mark.parametrize("count", [0, 2])
def test_fewer_than_five_reports_actual_count(monkeypatch, count):
    responses = [TOOL_CALL, selection(count)] if count else [TOOL_CALL]
    calls = simulated_openai(monkeypatch, responses)
    monkeypatch.setattr(agent, "search_restaurants", lambda *a: evidence(count) if count else SearchResult(AREA, []))
    result = agent.run_agent("식당 찾아줘", 37.5, 127)
    assert result["agent_used"] is True and len(result["restaurants"]) == count
    assert "다섯 곳" not in result["answer"]
    assert ("두 곳" if count else "확인하지 못했어") in result["answer"]
    assert len(calls) == (2 if count else 1)


def test_model_selection_cannot_invent_places_urls_or_addresses(monkeypatch):
    payload = {"restaurants": [
        {"name": "없는 식당", "source_id": "S1"},
        {"name": "검증 식당 1", "source_id": "S99"},
        {"name": "검증 식당 2", "source_id": "S1", "url": "https://evil.com"},
        {"name": "검증 식당 3", "source_id": "S1", "address": "상상 주소"},
        {"name": "검증 식당 4", "source_id": "S1"},
    ]}
    simulated_openai(monkeypatch, [TOOL_CALL, json.dumps(payload, ensure_ascii=False)])
    monkeypatch.setattr(agent, "search_restaurants", lambda *a: evidence())
    result = agent.run_agent("식당 찾아줘", 37.5, 127)
    assert [place["name"] for place in result["restaurants"]] == ["검증 식당 4"]
    assert "한 곳" in result["answer"]


@pytest.mark.parametrize("bad_selection", ["not JSON", '[]', '{"restaurants":"wrong"}', '{"restaurants":[],"answer":"invented"}'])
def test_malformed_selection_fails_truthfully(monkeypatch, bad_selection):
    simulated_openai(monkeypatch, [TOOL_CALL, bad_selection])
    monkeypatch.setattr(agent, "search_restaurants", lambda *a: evidence())
    result = agent.run_agent("식당 찾아줘", 37.5, 127)
    assert result["agent_used"] is False and result["restaurants"] == []


def test_llm_failure_never_exposes_raw_provider_details(monkeypatch):
    simulated_openai(monkeypatch, [RuntimeError("private upstream exception")])
    result = agent.run_agent("식당 찾아줘", 37.5, 127)
    assert result["agent_used"] is False and "Ollama" in result["answer"]
    assert "private" not in result["answer"]


@pytest.mark.parametrize("url", ["https://user:secret@host", "http://host/v1?key=secret", "http://host/other", "not-a-url"])
def test_invalid_ollama_configuration_is_rejected(url):
    with pytest.raises(ValueError):
        agent.run_agent("식당 찾아줘", 37.5, 127, ollama_url=url)


def test_repeated_tool_call_reuses_first_web_search(monkeypatch):
    searches = []
    monkeypatch.setattr(agent, "search_restaurants", lambda *a: searches.append(True) or evidence())
    tool = agent.NearbyRestaurantsTool(latitude=37.5, longitude=127)
    assert tool.call("{}") == tool.call("{}")
    assert searches == [True]
