from evaluation.evaluators import evaluate_case, route_from_agent_result, summarize


def test_route_is_read_from_agents_used():
    result = {"agents_used": ["supervisor", "market_analyst", "negotiation_strategist", "coach_critic"]}
    assert route_from_agent_result(result) == "market_analyst"


def test_expected_route_and_tool_pass():
    case = {
        "id": "ROUTE-01",
        "expected_route": "quotation_analyst",
        "expected_tools": ["compare_current_quotations"],
    }
    actual = {
        "agents_used": ["supervisor", "quotation_analyst", "negotiation_strategist", "coach_critic"],
        "tools_used": ["compare_current_quotations"],
        "answer": "Vendor B has the lower comparable total.",
    }
    assert evaluate_case(case, actual).passed


def test_missing_required_tool_fails():
    case = {"id": "ROUTE-02", "expected_route": "market_analyst",
            "expected_tools": ["search_market_information"]}
    actual = {"agents_used": ["supervisor", "market_analyst"],
              "tools_used": [], "answer": "Market data unavailable."}
    scored = evaluate_case(case, actual)
    assert scored.routing_passed
    assert not scored.tools_passed
    assert not scored.passed


def test_empty_answer_fails():
    case = {"id": "ROUTE-03", "expected_route": "general_assistant", "expected_tools": []}
    actual = {"agents_used": ["supervisor", "general_assistant"], "tools_used": [], "answer": " "}
    assert not evaluate_case(case, actual).answer_present


def test_summary_pass_rate():
    cases = [
        evaluate_case({"id": "A", "expected_route": "general_assistant", "expected_tools": []},
                      {"agents_used": ["general_assistant"], "tools_used": [], "answer": "Hello"}),
        evaluate_case({"id": "B", "expected_route": "market_analyst", "expected_tools": []},
                      {"agents_used": ["general_assistant"], "tools_used": [], "answer": "Hello"}),
    ]
    report = summarize(cases)
    assert report["total"] == 2
    assert report["passed"] == 1
    assert report["pass_rate"] == 0.5
