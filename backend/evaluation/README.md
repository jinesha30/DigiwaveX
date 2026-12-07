# Line-coding tutor benchmark

From the backend directory, run these commands with the project environment active.

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:ANONYMIZED_TELEMETRY = 'False'
python -m pytest tests/test_tutor.py tests/test_api.py --basetemp .tmp/line-coding-pytest -q
python -m evaluation.run_eval --output-dir .tmp/line-coding-benchmark
```

The benchmark calls the production FastAPI `POST /tutor` route in process.
It stubs `GeminiClient.generate` and enables the configured-provider branch.
Retrieval uses the production manifest, query, and Chroma retriever with a
fresh in-memory index and a locally cached `all-MiniLM-L6-v2` model. The runner
enables offline mode. The optional output directory receives `results.json`
and `eval_results.jsonl`. Existing evaluation artifacts and the original
`EVAL_SCHEMA.md` describe historical runs.

## What the offline runs cover

- The route builds its deterministic circuit before entering LangGraph. With a
  configured provider it runs retrieval, generation, structured claim
  verification, and composition. An incorrect explicit claim gets up to two
  retries, then the route returns the deterministic fallback. An unconfigured
  provider enters fallback before the graph runs.
- The verifier compares explicit `key=value` claims as numbers and lists and
  skips optional keys the draft omits. Exact-value questions recognized by
  the line-coding query patterns return oracle-rendered values and suppress
  the generated draft. Supported what-if scheme changes keep the same input
  bits and use the hypothetical oracle. Other answers can include generated
  explanations. Free-form explanation quality and factuality and live Gemini
  availability are outside the scope of these offline measurements.
- The old server runners inspected answer text with separate matchers, used
  `expected_topic` as the retrieval query, and credited a hit for any
  nonempty result. The checked-in historical `results.json` reported 100%
  correctness and zero Gemini calls. Its `c1` answer came from the keyless
  fallback and reported invalid wiring, while the fixture expected a healthy
  circuit. The correctness check compared the fallback to its own oracle
  without checking the fixture. On this
  branch the working-tree verifier accepted the sampled decimal, omitted,
  and multiline claims in one generation, while the committed verifier
  rejected them. The pre-fix route also displayed a draft claiming
  `dc_component=0.2` alongside a contradictory 99-volt assertion.
- Hit@k measures whether a chunk in the first k results from the route's
  retrieval query contains a labeled source section. The labels are
  hand-selected source ID and section heading pairs, independent of chunk
  UUIDs and ranking. Only labeled cases enter the denominator. The benchmark
  makes no claim about precision, recall, or generated prose quality.

## Answer-key audit

The fixed answer key uses independently worked per-bit sample pairs. For
`c1`, AMI on `10110` gives `++ 00 -- ++ 00`. The mean is 2/10 = 0.2 and
four adjacent pairs of samples change level. Manchester `10` gives
`-+ +-`, with two changes because the middle pair is equal. Polar NRZ-L
`101` gives `++ -- ++`, whose mean is 1/3. These rules were applied across
the distinct scheme and input pairs, including the target schemes for
what-if cases. The expected data stays fixed when the benchmark runs.

| Cases out of 50 | Before | After |
| --- | ---: | ---: |
| Invalid wiring | 47 | 9 |
| Invalid outside wiring diagnosis | 38 | 0 |
| Answer-key disagreements, including wiring verdict and faults | 47 | 0 |
| Waveform-key disagreements, including scheme, levels, DC and transitions | 37 | 0 |
| Labeled retrieval cases | 0 | 50 |

The before counts compare the original fixtures with the engine, using the
target encoder on the original bits for what-if cases. The fixed benchmark
checks the returned hypothetical values through `/tutor` itself.

The offline tutor and API suites passed all 40 tests. The benchmark completed
all 50 cases with zero route errors. On the 50 labeled cases, hit@1 was
72% (36/50), hit@3 was 90% (45/50), and hit@5 was 96% (48/50).
