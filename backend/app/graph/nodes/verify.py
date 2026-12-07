"""Check explicit claims in a tutor draft against the circuit oracle."""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from app.graph.oracle_facts import EXPERIMENT_FIELDS


LINE_FIELDS = ("levels", "dc_component", "transitions", "samples_per_bit", "scheme")
FIELD_NAMES = {
    field.lower(): field
    for group in (LINE_FIELDS, *EXPERIMENT_FIELDS.values())
    for field in group
}
CLAIM_FIELD = re.compile(r"\b(" + "|".join(FIELD_NAMES) + r")\s*=\s*", re.IGNORECASE)
VALUE_END = r"(?=$|[\s;:!?`*)\]]|,(?!\d)|\.(?:\s|$))"
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?" + VALUE_END)
WAVEFORM = re.compile(r"\[[^\]]*\]")
SCHEME = re.compile(r"[\w-]+" + VALUE_END)


def _read_claim(field: str, expected: Any, draft: str, start: int) -> tuple[str, Any]:
    pattern = WAVEFORM if field == "levels" else SCHEME if isinstance(expected, (str, bool)) else NUMBER
    match = pattern.match(draft, start)
    if match is None:
        return "<invalid value>", None

    text = match.group()
    if field == "levels":
        try:
            values = json.loads(text, parse_float=Decimal)
        except (ValueError, InvalidOperation, RecursionError):
            return "<invalid waveform list>", None
        if any(type(value) not in (int, Decimal) for value in values):
            return "<invalid waveform list>", None
        return text, values
    if isinstance(expected, bool):
        return text, {"true": True, "false": False}.get(text.lower())
    if isinstance(expected, str):
        return text, text
    try:
        return text, Decimal(text)
    except InvalidOperation:
        return "<invalid number>", None


def verify(state: dict[str, Any]) -> dict[str, Any]:
    """Check every explicit oracle claim and retain discrepancies for a retry."""
    oracle = answer_oracle(state)
    draft = (state.get("tutor") or {}).get("draft_answer") or ""
    checks: list[dict[str, Any]] = []
    discrepancies: list[str] = []

    for marker in CLAIM_FIELD.finditer(draft):
        field = FIELD_NAMES[marker.group(1).lower()]
        expected = oracle.get(field)
        if expected is None:
            continue

        text, actual = _read_claim(field, expected, draft, marker.end())
        if type(expected) in (int, float):
            passed = actual == Decimal(str(expected))
            if field == "dc_component":
                # Generation formats the oracle's DC value to four decimal places.
                passed = passed or actual == Decimal(f"{expected:.4f}")
        else:
            passed = actual == expected

        if not passed:
            discrepancies.append(f"draft {field}={text} does not match oracle {field}={expected}")
        checks.append(
            {
                "name": f"{field}_levels",
                "claim": f"{field}={text}",
                "expected": f"{field}={expected}",
                "source": "oracle",
                "passed": passed,
            }
        )

    oracle_agreement = sum(check["passed"] for check in checks) / len(checks) if checks else 1.0
    reranked = (state.get("knowledge") or {}).get("reranked") or []
    if reranked and not any(chunk.get("chunk_id") for chunk in reranked):
        discrepancies.append("Retrieved evidence has no chunk IDs.")
        checks.append(
            {
                "name": "citation",
                "claim": "retrieved evidence",
                "expected": "one or more chunk IDs",
                "source": "reranked_chunks",
                "passed": False,
            }
        )

    return {
        "verification": {
            "verification": {
                "checks": checks,
                "passed": not discrepancies,
                "discrepancies": discrepancies,
                "oracle_agreement": oracle_agreement,
                "evidence_support": min(1.0, len(reranked) / 5.0) if reranked else 0.5,
            },
        }
    }


def answer_oracle(state: dict[str, Any]) -> dict[str, Any]:
    """Use the hypothetical oracle when a change to a valid circuit was computed."""
    circuit = state.get("circuit") or {}
    what_if = (state.get("tutor") or {}).get("what_if") or {}
    hypothetical = what_if.get("oracle_result") or {}
    if (circuit.get("wiring_status") or {}).get("valid") and hypothetical.get("kind") == "line_coding":
        return hypothetical
    return circuit.get("oracle") or {}
