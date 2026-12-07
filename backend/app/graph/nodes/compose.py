"""app/graph/nodes/compose.py — node 10 of 10.

Runs when the graph finishes. Assembles the final structured response from
the canonical homes of every fact:

    * answer       - the tutor's prose draft (optionally post-processed)
    * diagnosis_summary - deterministic summary from the diagnose node
    * faults       - the engine's deterministic faults
    * citations    - chunk_ids the generator actually used
    * what_if      - optional hypothetical result
    * confidence   - from score_confidence
    * stage / next_action - lifecycle + routing guidance for the UI

The compose node is the single output contract. It never reads from a
secondary source to fill the response: every field comes from its one
canonical home, which keeps the response auditable.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.graph.state import ExperimentStage, HintLevel
from app.graph.oracle_facts import experiment_facts, render_experiment_values

_VALUE_REQUEST = re.compile(
    r"\b(?:exact|numerical|how (?:many|much)|calculate|compute|determine|quantify"
    r"|give(?: me)?|list|show(?: me)?|report|what(?:'s| (?:is|are|does|would))"
    r"|which (?:line )?code)\b|^\s*is the dc component\b",
    re.IGNORECASE,
)
_CIRCUIT_VALUE = re.compile(
    r"\b(?:volt\w*|levels?|samples?|transitions?|dc|offset|average|mean"
    r"|polarity|waveform|bits?|scheme|output|produce|code gives|amplitude|values?)\b",
    re.IGNORECASE,
)
_SHORT_VALUE_REQUEST = re.compile(
    r"\s*(?:the )?(?:dc component|dc offset|waveform levels|transition count|samples per bit)"
    r"\s*\??\s*", re.IGNORECASE
)
_EXPERIMENT_VALUE = re.compile(
    r"\b(?:modulation (?:index|depth)|overmodulat\w*|pattern|envelope|nyquist rate"
    r"|alias\w*|(?:sampling|message|carrier) (?:rate|frequency)|amplitude"
    r"|power|efficiency|cutoff|duty cycle|aperture loss|values?)\b",
    re.IGNORECASE,
)
_CURRENT_EXPERIMENT = re.compile(
    r"\b(?:my|this|current|configured|here|exact|numerical|calculate|compute"
    r"|determine|how (?:much|many))\b", re.IGNORECASE
)
_SHORT_EXPERIMENT_VALUE = re.compile(
    r"\s*(?:the )?(?:modulation index|nyquist rate|alias frequency)\s*\??\s*",
    re.IGNORECASE,
)


def _circuit_values(oracle: dict[str, Any]) -> str:
    return (
        f"Encoding scheme: {oracle['scheme']}\n"
        f"Waveform levels (normalized): {oracle['levels']}\n"
        f"DC component: {oracle['dc_component']}\n"
        f"Transitions: {oracle['transitions']}\n"
        f"Samples per bit: {oracle['samples_per_bit']}"
    )


def compose(state: dict[str, Any]) -> dict[str, Any]:
    """Node 10: produce the final response snapshot."""
    tutor = state.get("tutor") or {}
    circuit = state.get("circuit") or {}
    knowledge = state.get("knowledge") or {}

    answer = tutor.get("draft_answer")
    if not answer:
        answer = "I'm not sure how to answer that yet. Please ask about the encoding scheme, wiring, or waveform — I'll point you at the right explanation."

    diagnosis_summary = (circuit.get("diagnosis") or {}).get("summary")
    faults = (circuit.get("diagnosis") or {}).get("faults") or []
    citations = [
        c.get("chunk_id") for c in (knowledge.get("reranked") or []) if c.get("chunk_id")
    ]
    what_if = tutor.get("what_if")

    oracle = circuit.get("oracle") or {}
    query = state.get("query", "")
    if oracle.get("kind") == "line_coding":
        hypothetical = (what_if or {}).get("oracle_result") or {}
        if (
            hypothetical.get("kind") == "line_coding"
            and hypothetical["scheme"] != oracle["scheme"]
            and (circuit.get("wiring_status") or {}).get("valid")
        ):
            answer = "Predicted circuit values\n\n" + _circuit_values(hypothetical)
        elif _SHORT_VALUE_REQUEST.fullmatch(query) or (
            _VALUE_REQUEST.search(query) and _CIRCUIT_VALUE.search(query)
        ):
            answer = "Current circuit values\n\n" + _circuit_values(oracle)
            if faults:
                answer = diagnosis_summary + "\n\n" + answer
    elif experiment_facts(oracle):
        if faults:
            answer = diagnosis_summary
        elif _SHORT_EXPERIMENT_VALUE.fullmatch(query) or (
            _EXPERIMENT_VALUE.search(query) and (
                (_VALUE_REQUEST.search(query) and _CURRENT_EXPERIMENT.search(query))
                or re.match(r"\s*is\b", query, re.IGNORECASE)
            )
        ):
            answer = "Current circuit values\n\n" + render_experiment_values(oracle)

    confidence = (state.get("verification") or {}).get("confidence")

    return {
        "final_response": {
            "turn_id": uuid.uuid4().hex[:12],
            "answer": answer,
            "hint_level": (state.get("tutor") or {}).get("hint_level", 0),
            "hint_text": (state.get("tutor") or {}).get("hint_text"),
            "diagnosis_summary": diagnosis_summary,
            "faults": faults,
            "citations": citations,
            "what_if": what_if,
            "confidence": confidence,
            "stage": (state.get("experiment") or {}).get("stage", "observe"),
            "next_action": state.get("next_action"),
            "enough_evidence": (state.get("knowledge") or {}).get("enough_evidence"),
        }
    }
