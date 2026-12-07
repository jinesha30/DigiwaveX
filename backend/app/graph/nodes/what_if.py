"""app/graph/nodes/what_if.py — node 7 of 10.

Answers "what if I..." questions by computing a hypothetical circuit with
the deterministic Experiment Engine. The engine is called with a modified
circuit (e.g. ``scheme=manchester`` on the same bits), and the resulting
``oracle_result`` is stored verbatim. The LLM never invents a hypothetical
waveform; the engine returns it.

The node writes its result into the tutor section so the verify and
compose nodes can diff the student's prediction against the engine's result.
"""

from __future__ import annotations

import re
from typing import Any

from app.experiments.engine import build_circuit_state

_SCHEME_NAMES = {
    "nrz": "nrz",
    "nrz-l": "nrz",
    "polar nrz": "nrz",
    "bipolar nrz": "nrz",
    "unipolar nrz": "nrz_unipolar",
    "nrz_unipolar": "nrz_unipolar",
    "manchester": "manchester",
    "ami": "ami",
    "unipolar rz": "rz_unipolar",
    "rz": "rz_unipolar",
    "rz_unipolar": "rz_unipolar",
    "bipolar rz": "bipolar_rz",
    "bipolar_rz": "bipolar_rz",
    "nrz-m": "nrzm",
    "nrzm": "nrzm",
}
_SCHEME_PATTERN = re.compile(
    r"\b(?:" + "|".join(map(re.escape, sorted(_SCHEME_NAMES, key=len, reverse=True))) + r")\b"
)


def what_if(state: dict[str, Any]) -> dict[str, Any]:
    """Node 7: compute a hypothetical oracle and store it on the tutor section."""
    query = state.get("query", "")
    circuit = state.get("circuit") or {}
    oracle = circuit.get("oracle") or {}
    if oracle.get("experiment") in ("am_modulation", "sampling_theorem"):
        return {}
    current_scheme = oracle.get("scheme")
    candidate_scheme = _guess_scheme(query, current_scheme) if current_scheme else None

    if candidate_scheme and candidate_scheme != current_scheme:
        hypothetical_inputs = {
            block["id"]: {item["id"]: item["value"] for item in block["inputs"]}
            for block in circuit.get("blocks", [])
        }
        hypothetical_inputs.setdefault("encoder", {})["scheme"] = candidate_scheme
        experiment_id = circuit.get("experiment_id") or (state.get("experiment") or {}).get("experiment_id")
        engine = build_circuit_state(experiment_id, hypothetical_inputs, circuit.get("connections", []))
        oracle = engine.get("oracle")

    # If still nothing, provide a minimal placeholder.
    if not oracle:
        oracle = {
            "scheme": current_scheme or "unknown",
            "levels": [],
            "dc_component": None,
            "transitions": 0,
            "bits": [],
        }

    # The student's prediction, verbatim, goes into the what_if result so it
    # can be diffed later.
    prediction = ""
    # (prediction comes from the graph input; here we leave it empty and let
    #  compose build the hypothesis text from the query.)
    hypothesis = f"same bits, scheme={candidate_scheme or current_scheme or 'unchanged'}"

    return {
        "tutor": {
            "what_if": {
                "hypothesis": hypothesis,
                "prediction": prediction,
                "prediction_levels": None,
                "oracle_result": oracle,
                "match": False,
                "explanation": f"Recomputed with scheme={candidate_scheme or current_scheme or 'unchanged'}.",
            }
        }
    }


def _guess_scheme(query: str, current: str) -> str | None:
    """Return the first mentioned scheme that differs from the current one."""
    for match in _SCHEME_PATTERN.finditer(query.lower()):
        scheme = _SCHEME_NAMES[match.group()]
        if scheme != current:
            return scheme
    return None
