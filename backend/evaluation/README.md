# Basic Procurement Copilot Evaluation

## What this evaluates
- Supervisor routing, inferred from the API's `agents_used` response field.
- Required tool usage, checked against `tools_used`.
- Whether the API returned a non-empty answer.

This is a deterministic smoke-evaluation layer, not an LLM-as-judge or proof
of factual correctness. Continue using LangSmith traces and human review for
answer quality, grounding, and prompt-injection behavior.

## Run unit tests
From the backend directory, with the backend virtual environment active:

```bash
pytest -q
```

## Score real application outputs without extra LLM calls
1. Use the five prompts in `evaluation/dataset.json` with the chat endpoint.
2. Save the response for each case in `evaluation/results.json`:

```json
[
  {
    "case_id": "ROUTE-01",
    "result": {
      "answer": "Example answer",
      "agents_used": ["supervisor", "quotation_analyst", "negotiation_strategist", "coach_critic"],
      "tools_used": ["compare_current_quotations"]
    }
  }
]
```

3. Run:

```bash
python -m evaluation.run_evaluation --input evaluation/results.json
```

The runner writes `evaluation/report.json` and exits with code 1 if any case fails.
It makes no Gemini, Tavily, Gmail, or LangSmith API calls.

## Important
- Use synthetic/non-confidential procurement examples.
- Do not put buyer walk-away prices, real supplier secrets, API keys, or Gmail
  credentials in evaluation datasets or result files.
- A passing route/tool check does not mean the answer is factually correct.
