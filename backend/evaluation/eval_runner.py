"""Offline, line-coding-only benchmark through the production /tutor route."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from unittest.mock import patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.dataset import CASES


def build_payload(case):
    return {
        "experiment_id": "line_coding",
        "student_query": case["question"],
        "block_inputs": case["block_inputs"],
        "connections": case["connections"],
    }


def key_disagreements(case, oracle, wiring):
    actual = {
        "expected_schema": oracle.get("scheme"),
        "expected_levels": oracle.get("levels"),
        "expected_dc": oracle.get("dc_component"),
        "expected_transitions": oracle.get("transitions"),
        "expected_verdict": "healthy" if wiring["valid"] else "invalid",
        "expected_faults": sorted(
            f"{label} {wire['from']} -> {wire['to']}"
            for field, label in (("missing", "Missing"), ("unexpected", "Unexpected"))
            for wire in wiring[field]
        ),
    }
    return [
        key for key, value in actual.items()
        if value != (sorted(case[key]) if key == "expected_faults" else case[key])
    ]


def summarize(rows):
    labeled = [row for row in rows if row["relevant_sections"]]
    return {
        "scope": "line-coding-only",
        "cases": len(rows),
        "invalid_wiring": sum(not row["valid_wiring"] for row in rows),
        "invalid_outside_wiring_diagnosis": sum(
            not row["valid_wiring"] and row["category"] != "wiring" for row in rows
        ),
        "answer_key_disagreements": sum(bool(row["key_disagreements"]) for row in rows),
        "waveform_key_disagreements": sum(
            bool(set(row["key_disagreements"]) - {"expected_verdict", "expected_faults"})
            for row in rows
        ),
        "labeled_retrieval_cases": len(labeled),
        "hit_at_k": {
            k: sum(any(row["relevant_ranks"][:k]) for row in labeled) / len(labeled)
            for k in (1, 3, 5)
        } if labeled else {},
        "route_errors": sum(bool(row.get("route_error")) for row in rows),
    }


def run(cases):
    # Offline flags also prevent the embedding loader from contacting Hugging Face.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["ANONYMIZED_TELEMETRY"] = "False"

    import chromadb
    from fastapi.testclient import TestClient

    from app import api
    from app.graph.nodes import retrieve
    from app.ingestion.ingestion import KnowledgeBase
    from app.llm.client import GeminiClient

    kb = KnowledgeBase.from_manifest(client=chromadb.EphemeralClient())
    kb.add()
    labels_in_index = {
        (chunk["metadata"]["source"], heading)
        for chunk in kb.documents
        for heading in chunk["metadata"].get("headings", [])
    }

    rows = []
    retrieved = []
    original_retrieve = kb.retrieve

    def record_retrieval(query, n_results):
        results = original_retrieve(query, n_results=n_results)
        retrieved.extend(results)
        return results

    with (
        patch.object(api, "is_gemini_configured", return_value=True),
        patch.object(GeminiClient, "generate", return_value="Consider how the encoding maps the input bits."),
        patch.object(retrieve, "_get_knowledge_base", return_value=kb),
        patch.object(kb, "retrieve", side_effect=record_retrieval),
        TestClient(api.app) as client,
    ):
        for case in cases:
            retrieved.clear()
            response = client.post("/tutor", json=build_payload(case))
            response.raise_for_status()
            body = response.json()
            wiring = body["deterministic_wiring_status"]
            oracle = body["deterministic_oracle"]
            if case["category"] == "what-if":
                oracle = (body["what_if"] or {}).get("oracle_result") or {}
            labels = set(case.get("relevant_sections", []))
            if labels - labels_in_index:
                raise ValueError(f"{case['id']} labels absent from index: {labels - labels_in_index}")
            rows.append({
                "id": case["id"],
                "category": case["category"],
                "valid_wiring": wiring["valid"],
                "key_disagreements": key_disagreements(case, oracle, wiring),
                "oracle": oracle,
                "wiring": wiring,
                "relevant_sections": sorted(labels),
                "retrieved_chunks": [chunk["chunk_id"] for chunk in retrieved],
                "relevant_ranks": [
                    any((chunk["metadata"]["source"], heading) in labels
                        for heading in chunk["metadata"].get("headings", []))
                    for chunk in retrieved
                ],
                "route_error": body["error"],
                "answer": body["answer"],
            })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="Optional destination for JSON and JSONL results")
    args = parser.parse_args()
    logging.basicConfig(level=logging.ERROR)
    rows = run(CASES)
    summary = summarize(rows)
    print(json.dumps(summary, indent=2))
    if args.output_dir:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "results.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        (args.output_dir / "eval_results.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )
    return int(any(summary[key] for key in (
        "route_errors", "answer_key_disagreements", "invalid_outside_wiring_diagnosis"
    )))


if __name__ == "__main__":
    raise SystemExit(main())
