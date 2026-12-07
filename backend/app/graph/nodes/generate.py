"""app/graph/nodes/generate.py — node 5 of 10.

Calls the configured Gemini model to draft an answer. The model receives a
structured prompt: deterministic circuit state, the oracle result, the
diagnosis, the retrieved knowledge, and the current student context. The
prompt explicitly forbids the model from inventing waveform numbers — it
must quote the injected oracle facts and explain them.

This node is the only one that talks to Gemini. Everything else guards
against the LLM drifting from ground truth.

The client boundary is in ``app.llm.client`` so the node can be tested by
monkeypatching ``client.generate`` without a real API key.
"""

from __future__ import annotations

from typing import Any

from app.graph.nodes.verify import answer_oracle
from app.graph.oracle_facts import experiment_facts
from app.llm.client import GeminiClient


def _prompt(state: dict[str, Any]) -> str:
    """Build the prompt that the generator sees.

    Facts are injected verbatim into the prompt so the model is anchored to
    the deterministic engine. The LLM's role is explanation and
    pedagogy, not computation.
    """
    query = state.get("query", "")
    ctx = state.get("circuit", {})
    wiring = ctx.get("wiring_status") or {}
    oracle = answer_oracle(state)
    # The engine's oracle is a dict, but guard against any corruption
    # upstream so we never call methods on a non-dict.
    if not isinstance(oracle, dict):
        oracle = {}
    diagnosis = ctx.get("diagnosis") or {}
    faults = diagnosis.get("faults") or []
    if not isinstance(faults, list):
        faults = []
    knowledge = state.get("knowledge", {})
    if not isinstance(knowledge, dict):
        knowledge = {}
    reranked = knowledge.get("reranked") or []

    # --- Deterministic facts, quoted verbatim into the prompt ---
    facts = []
    if wiring.get("valid") is not True:
        if wiring.get("missing"):
            facts.append("MISSING: " + ", ".join(f"{m['from']} -> {m['to']}" for m in wiring["missing"]))
        if wiring.get("unexpected"):
            facts.append("UNEXPECTED: " + ", ".join(f"{u['from']} -> {u['to']}" for u in wiring["unexpected"]))
    experiment_fields = experiment_facts(oracle)
    if experiment_fields:
        if wiring.get("valid") is True:
            facts.extend(f"{field}={oracle[field]}" for field in experiment_fields)
    elif oracle:
        facts.append(f"scheme={oracle.get('scheme')}")
        if oracle.get("levels") is not None:
            facts.append(f"levels={oracle['levels']}")
        if oracle.get("transitions") is not None:
            facts.append(f"transitions={oracle['transitions']}")
        if oracle.get("samples_per_bit") is not None:
            facts.append(f"samples_per_bit={oracle['samples_per_bit']}")
        if oracle.get("dc_component") is not None:
            facts.append(f"dc_component={oracle['dc_component']:.4f}")

    # --- The knowledge the student is citing ---
    kb_notes = ""
    if reranked:
        items = []
        for c in reranked:
            tags = c.get("metadata", {}).get("tags", [])
            title = c.get("metadata", {}).get("title", "")
            heading = c.get("metadata", {}).get("heading", "")
            label = f"[{', '.join(tags)}] {title}" if title else f"[{heading}]" if heading else ""
            items.append(f"{label or '?'} {c.get('text', '')[:400]}")
        kb_notes = "The following knowledge refers to this student question:\n" + "\n".join(items)

    # --- Diagnosis wording ---
    diag_text = ""
    if faults:
        diag_text = "The deterministic diagnosis found the following faults:\n" + "\n".join(f"  - {f['name']} ({f['evidence']})" for f in faults[:4])

    lab = {"am_modulation": "AM modulation", "sampling_theorem": "sampling theorem"}.get(
        ctx.get("experiment_id"), "line-coding"
    )
    prompt = f"""You are a friendly digital-communication tutor helping a student in the DigiWave X {lab} lab.

The student asked this question:
"""
    prompt += f"  {query}\n\n"

    if facts:
        prompt += "Ground-truth circuit facts (deterministic, from the engine):\n"
        for f in facts:
            prompt += f"  {f}\n"
        prompt += "\n"

    if diag_text:
        prompt += "Deterministic diagnosis:\n" + diag_text + "\n\n"

    if kb_notes:
        prompt += "Knowledge that was retrieved for this question:\n" + kb_notes + "\n\n"

    prompt += """Rules
-----
1. You are a tutor. Explain the concept, point out misconceptions, and give a hint if asked. Do NOT calculate circuit truth.
2. You may ONLY use the values in "Ground-truth circuit facts" for live circuit values. When stating any of those values, use the same key=value format as the facts.
3. If the circuit is not wired correctly, explain the wiring faults first, then explain the concept they reveal.
4. When quoting levels, use the list exactly as printed (e.g. [1.0, 1.0, 0.0, 0.0, -1.0, -1.0]).
5. If there is no relevant knowledge, say so and lean on the ground-truth facts.
6. Write clearly for a student who is new to the experiment.

Answer the student's question directly and concisely, but thoroughly enough to be useful.
"""

    return prompt


def generate(state: dict[str, Any]) -> dict[str, Any]:
    """Node 5: call Gemini with the grounded prompt and return a draft answer."""
    prompt = _prompt(state)
    verification = state.get("verification") or {}
    previous = verification.get("verification") or {}
    retry_count = verification.get("retry_count", 0)
    if previous.get("passed") is False:
        retry_count += 1
        feedback = "\n".join(f"- {item}" for item in previous["discrepancies"])
        prompt += f"\nCorrect these verification discrepancies from the previous draft:\n{feedback}\n"

    user_message = str(state.get("query", "")).strip()
    response = GeminiClient().generate(
        system_prompt=prompt,
        user_message=user_message or "Please explain the current circuit state.",
    )

    return {
        "verification": {"retry_count": retry_count},
        "tutor": {
            "draft_answer": response.strip(),
            "facts_used": [],
            "citations": [],
            "hint_level": 0,
            "hint_text": None,
        }
    }
