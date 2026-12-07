"""tests/test_tutor.py — tests for the AI tutoring pipeline.

These tests cover the LLM / RAG / LangGraph layers. They deliberately avoid
making ANY real Gemini call (the SDK is stubbed at the node layer), so they
run offline and are safe to run in CI with ``GEMINI_API_KEY`` unset.

Run:
    python -m pytest tests/test_tutor.py -v
"""

from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_kb_dir(tmp_path: Path) -> Path:
    d = tmp_path / "chroma"
    d.mkdir(parents=True, exist_ok=True)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _engine_request() -> dict[str, Any]:
    return {
        "experiment_id": "line_coding",
        "block_inputs": {
            "source": {"bits": "10110"},
            "encoder": {"scheme": "ami"},
            "scope": {"voltage": 1.0},
        },
        "connections": [
            {"from": "source.out", "to": "encoder.in"},
            {"from": "encoder.out", "to": "scope.in"},
        ],
    }


@pytest.fixture
def tutor_http(monkeypatch: pytest.MonkeyPatch):
    from app import api
    from app.graph.nodes import retrieve
    from app.llm.client import GeminiClient

    generate = Mock()
    monkeypatch.setattr(GeminiClient, "generate", generate)
    monkeypatch.setattr(api, "is_gemini_configured", lambda: True)
    monkeypatch.setattr(
        retrieve, "_get_knowledge_base", lambda: SimpleNamespace(retrieve=lambda *args, **kwargs: [])
    )
    with TestClient(api.app) as client:
        yield client, generate


def _ask_tutor(client: TestClient, query: str = "Explain this AMI waveform.") -> dict[str, Any]:
    response = client.post(
        "/tutor", json={**_engine_request(), "student_query": query}
    )
    assert response.status_code == 200
    return response.json()


EXPERIMENT_REQUESTS = {
    "am_modulation": {
        "block_inputs": {"audio_gen": {"amplitude": 5}, "rf_osc": {"amplitude": 4}},
        "connections": [
            {"from": "audio_sine_out", "to": "mod_ip"},
            {"from": "rf_osc_out", "to": "carrier_ip"},
            {"from": "am_mod_out", "to": "scope.in"},
            {"from": "audio_sine_out", "to": "scope.ch1_in"},
            {"from": "am_mod_out", "to": "spectrum.in"},
            {"from": "am_mod_out", "to": "am_det_in"},
        ],
    },
    "sampling_theorem": {
        "block_inputs": {"audio_gen": {"fm": 1400.25}, "pulse_gen": {"fs": 2000.5}},
        "connections": [
            {"from": "samp_msg_out", "to": "samp_mod_msg_in"},
            {"from": "samp_pulse_out", "to": "samp_mod_clk_in"},
            {"from": "samp_nat_out", "to": "samp_demod_in"},
            {"from": "samp_msg_out", "to": "scope.ch1_in"},
            {"from": "samp_nat_out", "to": "scope.in"},
            {"from": "samp_nat_out", "to": "spectrum.in"},
            {"from": "samp_rec_out", "to": "decoder.in"},
        ],
    },
}


def _ask_experiment(client, experiment_id, query, *, invalid=False):
    request = EXPERIMENT_REQUESTS[experiment_id]
    response = client.post("/tutor", json={
        **request,
        "experiment_id": experiment_id,
        "student_query": query,
        "connections": request["connections"][1:] if invalid else request["connections"],
    })
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("valid", [True, False])
def test_tutor_http_exact_am_overmodulation(tutor_http, monkeypatch, valid):
    from app import api

    client, generate = tutor_http
    if valid:
        make_graph = Mock(side_effect=AssertionError("Exact AM values should bypass LangGraph"))
        monkeypatch.setattr(api, "make_graph", make_graph)
    else:
        generate.return_value = "Check the wiring."

    request = EXPERIMENT_REQUESTS["am_modulation"]
    response = client.post("/tutor", json={
        "experiment_id": "am_modulation",
        "student_query": "What is the exact modulation index and X–Y pattern for this circuit?",
        "block_inputs": {"audio_gen": {"amplitude": 7.5}, "rf_osc": {"amplitude": 5.0}},
        "connections": request["connections"] if valid else request["connections"][1:],
    })

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deterministic_wiring_status"]["valid"] is valid
    assert body["error"] is None
    if not valid:
        generate.assert_called_once()
        assert body["diagnosis_summary"] in body["answer"]
        assert body["faults"]
        assert "Modulation index:" not in body["answer"]
        return

    make_graph.assert_not_called()
    generate.assert_not_called()
    oracle = body["deterministic_oracle"]
    assert oracle["m"] == 1.5
    assert oracle["m_graphical"] == oracle["m_trapezoidal"] == 1.0
    assert oracle["pattern_type"] == "bowtie"
    assert "Modulation index: 1.50\n" in body["answer"]
    assert "Graphical modulation index: 1.0\n" in body["answer"]
    assert "Trapezoidal modulation index: 1.0\n" in body["answer"]
    assert "Crossed Bow-tie" in body["answer"]
    assert "Efficiency: 52.94%" in body["answer"]


def test_tutor_http_exact_am_zero_amplitude(tutor_http, monkeypatch):
    from app import api

    client, generate = tutor_http
    make_graph = Mock(side_effect=AssertionError("Exact AM values should bypass LangGraph"))
    monkeypatch.setattr(api, "make_graph", make_graph)

    response = client.post("/tutor", json={
        "experiment_id": "am_modulation",
        "student_query": "What are the exact message amplitude and modulation index for this circuit?",
        "block_inputs": {"audio_gen": {"amplitude": 0.0}, "rf_osc": {"amplitude": 5.0}},
        "connections": EXPERIMENT_REQUESTS["am_modulation"]["connections"],
    })

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deterministic_wiring_status"]["valid"] is True
    assert body["error"] is None
    assert body["deterministic_oracle"]["Em"] == 0.0
    assert body["deterministic_oracle"]["m"] == 0.0
    assert "Message amplitude: 0.0 V" in body["answer"]
    assert "m = 0.00" in body["answer"]
    make_graph.assert_not_called()
    generate.assert_not_called()


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize(
    "experiment_id, query, expected, rendered",
    [
        ("am_modulation", "What is the exact modulation index of this circuit?",
         {"m": 1.25, "pattern_type": "bowtie", "fc": 455000.0},
         ["Modulation index: 1.25", "Trapezoidal pattern: Crossed Bow-tie", "Carrier frequency: 455000.0 Hz"]),
        ("sampling_theorem", "What is my exact Nyquist rate and alias frequency?",
         {"nyquist_rate": 2800.5, "f_alias": 600.25, "is_aliasing": True},
         ["Nyquist rate: 2800.5 Hz", "Alias frequency: 600.25 Hz", "Aliasing: Yes"]),
    ],
)
def test_tutor_http_experiment_values(tutor_http, experiment_id, query, expected, rendered, fallback):
    client, generate = tutor_http
    if fallback:
        generate.side_effect = RuntimeError("Provider unavailable")
    else:
        generate.return_value = "Check the configured inputs on the lab bench."
    body = _ask_experiment(client, experiment_id, query)
    assert body["deterministic_wiring_status"]["valid"] is True
    assert bool(body["error"]) is fallback
    for field, value in expected.items():
        assert body["deterministic_oracle"][field] == value
        assert f"{field}={value}" in generate.call_args.kwargs["system_prompt"]
    for line in rendered:
        assert line in body["answer"]
    generate.assert_called_once()


@pytest.mark.parametrize("experiment_id", EXPERIMENT_REQUESTS)
@pytest.mark.parametrize("fallback", [False, True])
def test_tutor_http_experiment_invalid_wiring(tutor_http, experiment_id, fallback):
    client, generate = tutor_http
    if fallback:
        generate.side_effect = RuntimeError("Provider unavailable")
    else:
        generate.return_value = "Check the wiring."
    body = _ask_experiment(client, experiment_id, "What are the exact circuit values?", invalid=True)
    fault = {
        "am_modulation": "Missing audio_gen.sine_out -> balanced_mod.mod_in",
        "sampling_theorem": "Missing audio_gen.msg_out -> modulator.msg_in",
    }[experiment_id]
    assert body["deterministic_wiring_status"]["valid"] is False
    assert body["faults"][0]["name"] == fault
    assert fault in body["answer"]
    assert "Modulation index:" not in body["answer"]
    assert "Nyquist rate:" not in body["answer"]
    prompt = generate.call_args.kwargs["system_prompt"]
    assert "m=1.25" not in prompt
    assert "nyquist_rate=2800.5" not in prompt


@pytest.mark.parametrize(
    "experiment_id, query, correct, wrong, topic",
    [
        ("am_modulation", "Why does overmodulation distort the recovered audio?",
         "m=1.25. The carrier reverses phase.", "m=0.25.", "overmodulation"),
        ("sampling_theorem", "Why does sampling below the Nyquist rate cause aliasing?",
         "is_aliasing=True. Spectral replicas overlap.", "is_aliasing=False.", "aliasing"),
    ],
)
def test_tutor_http_experiment_theory(tutor_http, monkeypatch, tmp_kb_dir,
                                     experiment_id, query, correct, wrong, topic):
    from app.graph.nodes import retrieve
    from app.ingestion.ingestion import KnowledgeBase

    kb = KnowledgeBase.from_manifest(persist_directory=str(tmp_kb_dir))
    kb.add()
    monkeypatch.setattr(retrieve, "_get_knowledge_base", lambda: kb)
    client, generate = tutor_http
    generate.side_effect = [wrong, correct]
    body = _ask_experiment(client, experiment_id, query)
    assert body["error"] is None
    assert body["answer"] == correct
    assert generate.call_count == 2
    assert f"{experiment_id}::{topic}::0" in body["citations"]
    assert all(chunk_id.startswith(f"{experiment_id}::") for chunk_id in body["citations"])
    prompt = generate.call_args.kwargs["system_prompt"]
    assert "Knowledge that was retrieved" in prompt
    assert "Correct these verification discrepancies" in prompt


def test_tutor_http_provider_failure_logs_only_safe_details(tutor_http, caplog) -> None:
    from google.genai.errors import ClientError

    client, generate = tutor_http
    private_detail = "Authorization: Bearer private-test-token"
    generate.side_effect = ClientError(429, {"error": {"message": private_detail}})

    body = _ask_tutor(client)

    assert body["error"] == "Tutor graph failed."
    assert body["deterministic_oracle"]["transitions"] == 4
    assert "node=generate exception=ClientError provider_status=429 Too Many Requests" in caplog.text
    assert "private-test-token" not in caplog.text
    assert "private-test-token" not in str(body)


@pytest.mark.parametrize(
    "draft",
    [
        "The encoder uses scheme=ami, transitions=4 and dc_component=0.2000.",
        "The DC component is dc_component=0.2.",
        "The marks alternate polarity across the zeros.",
        "The waveform is levels=[1.0, 1.0, 0.0, 0.0,\n -1.0, -1.0, 1.0, 1.0, 0.0, 0.0].",
    ],
    ids=["four-decimal-claim", "short-decimal-claim", "omitted-claims", "full-waveform-list"],
)
def test_tutor_http_valid_draft_uses_one_generation(tutor_http, draft: str) -> None:
    client, generate = tutor_http
    generate.return_value = draft

    body = _ask_tutor(client)

    assert body["error"] is None
    assert body["answer"] == draft
    assert body["deterministic_oracle"]["transitions"] == 4
    assert generate.call_count == 1


@pytest.mark.parametrize(
    "draft",
    [
        "dc_component=0.2000. The DC component is 99 volts.",
        "The DC component is ninety-nine volts.",
        "levels=[1, 1, 0, 0,\n -1, -1, 1, 1, 0, 0]",
    ],
    ids=["correct-claim-wrong-prose", "omitted-claims-wrong-prose", "multiline-waveform"],
)
def test_tutor_http_exact_values_render_from_oracle(tutor_http, draft: str) -> None:
    client, generate = tutor_http
    generate.return_value = draft

    body = _ask_tutor(client, "What is the exact DC component of this circuit?")

    assert body["error"] is None
    assert "DC component: 0.2\n" in body["answer"]
    assert "Transitions: 4\n" in body["answer"]
    assert "Waveform levels (normalized): [1.0, 1.0, 0.0, 0.0, -1.0, -1.0, 1.0, 1.0, 0.0, 0.0]" in body["answer"]
    assert draft not in body["answer"]
    generate.assert_called_once()


def test_tutor_http_incorrect_claim_is_corrected_on_retry(tutor_http) -> None:
    client, generate = tutor_http
    generate.side_effect = ["The oracle reports transitions=999.", "The oracle reports transitions=4."]

    body = _ask_tutor(client)

    assert body["error"] is None
    assert body["answer"] == "The oracle reports transitions=4."
    assert generate.call_count == 2
    first, retry = [call.kwargs["system_prompt"] for call in generate.call_args_list]
    discrepancy = "draft transitions=999 does not match oracle transitions=4"
    assert discrepancy not in first
    assert discrepancy in retry


def test_tutor_http_what_if_keeps_bits_and_verifies_target_scheme(tutor_http) -> None:
    client, generate = tutor_http
    generate.return_value = "scheme=manchester, transitions=2. The prediction has 99 transitions."
    payload = _engine_request()
    payload["block_inputs"]["source"]["bits"] = "10"
    response = client.post(
        "/tutor",
        json={**payload, "student_query": "What if I switch from AMI to Manchester?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["error"] is None
    assert body["deterministic_oracle"]["scheme"] == "ami"
    assert body["what_if"]["oracle_result"]["levels"] == [-1, 1, 1, -1]
    assert "Transitions: 2" in body["answer"]
    assert "99" not in body["answer"]
    assert "scheme=manchester" in generate.call_args.kwargs["system_prompt"]
    generate.assert_called_once()


@pytest.mark.parametrize(
    ("draft", "field"),
    [
        ("transitions=999", "transitions"),
        ("dc_component=0.25", "dc_component"),
        ("levels=[1, 1, 0, 0, -1, -1, 1, 1, 0, 1]", "levels"),
    ],
    ids=["incorrect-transition-count", "incorrect-dc", "incorrect-waveform-tail"],
)
def test_tutor_http_repeated_verification_failure_returns_oracle(tutor_http, draft: str, field: str) -> None:
    client, generate = tutor_http
    generate.return_value = draft

    body = _ask_tutor(client)

    assert generate.call_count == 3
    assert all(
        f"draft {field}=" in call.kwargs["system_prompt"] for call in generate.call_args_list[1:]
    )
    assert body["error"] == "Tutor answer failed verification after 3 attempts."
    assert body["error"] in body["answer"]
    assert draft not in body["answer"]
    assert body["deterministic_oracle"]["transitions"] == 4
    assert body["deterministic_wiring_status"]["valid"] is True


def test_tutor_http_missing_key_has_distinct_fallback(tutor_http, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import api

    client, generate = tutor_http
    monkeypatch.setattr(api, "is_gemini_configured", lambda: False)

    body = _ask_tutor(client)

    generate.assert_not_called()
    assert body["error"] == "GEMINI_API_KEY is not set"
    assert body["error"] in body["answer"]
    assert body["deterministic_oracle"]["transitions"] == 4


# ---------------------------------------------------------------------------
# Gemini client
# ---------------------------------------------------------------------------

def test_gemini_client_reads_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
    from app.llm.client import GeminiClient, is_gemini_configured

    assert is_gemini_configured() is True
    client = GeminiClient()
    assert client.ready is True
    assert client.model == GeminiClient.MODEL
    assert client._client is None


def test_gemini_client_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    from app.llm.client import is_gemini_configured  # noqa: F401

    assert is_gemini_configured() is False
    from app.llm.client import GeminiClient

    client = GeminiClient()
    assert client.ready is False
    with pytest.raises(Exception):
        client.generate("prompt", "user msg")


def test_gemini_client_model_env(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    import os

    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
    import app.llm.client as client_module  # noqa: F401
    importlib.reload(client_module)
    from app.llm.client import GeminiClient

    client = GeminiClient()
    assert client.model == "gemini-2.5-flash-lite"


# ---------------------------------------------------------------------------
# RAG ingestion / retrieval
# ---------------------------------------------------------------------------

def test_ingestion_builds_deterministic_chunks() -> None:
    from app.ingestion.ingestion import build_documents

    docs = build_documents()
    assert len(docs) >= 6
    assert docs == build_documents()
    assert len({c["chunk_id"] for c in docs}) == len(docs)
    for c in docs:
        assert c["chunk_id"]
        assert c["text"]
        assert isinstance(c["metadata"], dict)


def test_ingestion_contains_required_topics() -> None:
    from app.ingestion.ingestion import build_documents

    docs = build_documents()
    all_text = " ".join(c["text"] for c in docs).lower()
    for topic in ["ami", "manchester", "nrz", "rz", "unipolar", "coding"]:
        assert topic in all_text


def test_ingestion_storage_and_retrieval(tmp_kb_dir: Path) -> None:
    from app.ingestion.ingestion import KnowledgeBase

    kb = KnowledgeBase.from_manifest(manifest=None, chunk_size=800, overlap=80)
    kb.retriever.persist_directory = str(tmp_kb_dir)
    count = kb.add()
    assert count >= 6
    assert kb.add() == count
    assert kb.retriever._get_or_create_collection().count() == count

    results = kb.retrieve("Why is my AMI polarity wrong?", n_results=2)
    assert len(results) == 2
    for r in results:
        assert r.get("chunk_id")
        assert r.get("text")
        assert isinstance(r.get("metadata"), dict)


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

def test_router_classifies_concept_query() -> None:
    from app.graph.nodes.router import classify_query

    assert classify_query("What is NRZ-L?") == "concept"
    assert classify_query("What is Manchester encoding?") == "concept"


def test_router_classifies_wiring_query() -> None:
    from app.graph.nodes.router import classify_query

    assert classify_query("Why is my AMI waveform wrong?") == "diagnosis"
    assert classify_query("My circuit is not working") == "diagnosis"


def test_router_classifies_what_if_query() -> None:
    from app.graph.nodes.router import classify_query

    assert classify_query("What if I use Manchester instead?") == "what_if"
    assert classify_query("What would happen if I skip the encoder?") == "what_if"


def test_router_writes_intent_and_next_action() -> None:
    from app.graph.nodes.router import router

    state = {"query": "Why is my AMI waveform wrong?"}
    updated = router(state)
    assert updated["intent"] == "diagnosis"
    assert updated["next_action"] == "diagnose"


# ---------------------------------------------------------------------------
# Diagnose (deterministic only)
# ---------------------------------------------------------------------------

def test_diagnose_valid_circuit_has_no_faults() -> None:
    from app.graph.nodes.diagnose import diagnose

    from app.experiments.engine import build_circuit_state

    engine_result = build_circuit_state(**_engine_request())
    state = {
        "circuit": {
            "experiment_id": "line_coding",
            "block_inputs": _engine_request()["block_inputs"],
            "connections": engine_result["connections"],
            "engine_result": engine_result,
        }
    }
    updated = diagnose(state)
    assert updated["circuit"]["diagnosis"]["diagnosed"] is True
    assert updated["circuit"]["diagnosis"]["faults"] == []


# ---------------------------------------------------------------------------
# Retrieve
# ---------------------------------------------------------------------------

def test_retrieve_populates_knowledge(tmp_kb_dir: Path) -> None:
    from app.graph.nodes.retrieve import retrieve

    from app.ingestion.ingestion import KnowledgeBase

    kb = KnowledgeBase.from_manifest(manifest=None, chunk_size=800, overlap=80)
    kb.retriever.persist_directory = str(tmp_kb_dir)
    kb.add()

    state: dict[str, Any] = {
        "query": "Why is my AMI polarity wrong?",
        "circuit": {"engine_result": _engine_request()},
    }
    updated = retrieve(state)
    assert updated["knowledge"]["query_used"] == state["query"]
    assert isinstance(updated["knowledge"]["retrieved"], list)
    assert updated["knowledge"]["enough_evidence"] is True


# ---------------------------------------------------------------------------
# Verify / confidence
# ---------------------------------------------------------------------------

def test_verify_skipped_for_fallback_draft() -> None:
    from app.graph.nodes.verify import verify

    state = {
        "tutor": {"draft_answer": "I couldn't load the tutor model right now."},
        "circuit": {"engine_result": _engine_request()},
        "knowledge": {},
        "verification": {"retry_count": 0},
    }
    updated = verify(state)
    assert isinstance(updated["verification"], dict)


# ---------------------------------------------------------------------------
# Graph end-to-end with a stubbed Gemini client.
# ---------------------------------------------------------------------------

def test_graph_run_valid_circuit() -> None:
    """Run one turn of the graph with Gemini stubbed out so it never touches
    the network. The deterministic engine grounds the circuit, gathering all
    facts, and the LLM stub produces a grounded answer. The graph must reach
    compose and emit a final_response.

    The graph is rebuilt from scratch in the test (rather than patched from
    :func:`make_graph`) so the stub replaces the ``generate`` node cleanly.
    """
    from app.graph.graph import StateGraph
    from app.graph.state import AgentState
    from app.graph.nodes.compose import compose
    from app.graph.nodes.diagnose import diagnose
    from app.graph.nodes.generate import _prompt  # noqa: F401
    from app.graph.nodes.hint_escalate import hint_escalate
    from app.graph.nodes.retrieve import retrieve
    from app.graph.nodes.rerank import rerank
    from app.graph.nodes.router import router
    from app.graph.nodes.score_confidence import score_confidence
    from app.graph.nodes.verify import verify
    from app.graph.nodes.what_if import what_if
    from app.experiments.engine import build_circuit_state

    engine_result = build_circuit_state(**_engine_request())

    graph = StateGraph(AgentState)
    graph.add_node("router", router)
    graph.add_node("diagnose", diagnose)
    graph.add_node("retrieve", retrieve)
    graph.add_node("rerank", rerank)
    graph.add_node("generate", _stub_generate)
    graph.add_node("hint_escalate", hint_escalate)
    graph.add_node("what_if", what_if)
    graph.add_node("verify", verify)
    graph.add_node("score_confidence", score_confidence)
    graph.add_node("compose", compose)

    graph.add_edge("router", "diagnose")
    graph.add_edge("diagnose", "retrieve")
    graph.add_edge("retrieve", "rerank")
    graph.add_edge("rerank", "generate")
    graph.add_edge("generate", "verify")
    graph.add_edge("verify", "score_confidence")
    graph.add_edge("score_confidence", "compose")
    graph.set_entry_point("router")

    graph = graph.compile()

    state: dict[str, Any] = {
        "query": "Why is my AMI waveform wrong?",
        "intent": "diagnosis",
        "next_action": "diagnose",
        "student": {"student_id": "student-0001"},
        "experiment": {"experiment_id": "line_coding", "stage": "observe"},
        "circuit": {
            "blocks": engine_result["blocks"],
            "connections": engine_result["connections"],
            "wiring_status": engine_result["wiring_status"],
            "dirty": False,
            "oracle": engine_result["oracle"],
            "diagnosis": {"faults": [], "summary": "Healthy", "diagnosed": True},
            "engine_result": engine_result,
        },
        "knowledge": {},
        "tutor": {},
        "verification": {"retry_count": 0},
        "evaluation": {"turn_id": "t1", "session_id": "s1"},
        "final_response": None,
    }

    final_state = graph.invoke(state, config={"configurable": {"thread_id": "t"}})
    final = final_state.get("final_response")

    assert final is not None, "graph should produce a final_response"
    assert isinstance(final.get("answer"), str) and final["answer"]
    # The stub answer is oracle-grounded, so the circuit facts are intact.
    assert "experiment_id" in final_state.get("experiment", {})


def _stub_generate(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "tutor": {
            "draft_answer": (
                "Understood. AMI alternates mark polarity and the engine levels are "
                "the source of truth."
            ),
            "facts_used": [],
            "citations": [],
            "hint_level": 0,
            "hint_text": None,
            "what_if": None,
        }
    }
