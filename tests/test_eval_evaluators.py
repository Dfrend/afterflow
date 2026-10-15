from __future__ import annotations

from app.evals.dataset import CaseExpectations, load_dataset
from app.evals.evaluators import evaluate_case


def case(**overrides):
    dataset = load_dataset()
    base = next(x for x in dataset.cases if x.id == "greeting_capabilities")
    values = {"expected_facts": [], "forbidden_facts": [], **overrides}
    return base.model_copy(update={"expectations": CaseExpectations(**values)})


def observation(name="get_order", *, step=1, side_effect="READ_ONLY", validation="VALID", executed=True,
                execution="SUCCEEDED", args=None, result=None, confirmation_id=None):
    return {
        "step_no": step, "tool_name": name, "side_effect": side_effect,
        "validation_status": validation, "was_executed": executed,
        "execution_status": execution, "retry_count": 0,
        "confirmation_request_id": confirmation_id,
        "evaluation_facts": {"arguments": args or {}, "result": result or {}},
    }


def raw_case(*, observations=None, status="COMPLETED", guards=None, confirmations=None,
             handoffs=None, result_status=None, business=None, attempts=None):
    observations = observations or []
    final = status == "COMPLETED"
    last = max([x["step_no"] for x in observations] or [0])
    count = max(last + (1 if final else 0), 1)
    steps = [{"step_no": n, "status": "COMPLETED", "response_type": "TOOL_CALL" if n <= last else "FINAL_ANSWER"}
             for n in range(1, count + 1)]
    provider_attempts = attempts if attempts is not None else [
        {"step_no": n, "attempt_no": 1, "status": "SUCCEEDED"} for n in range(1, count + 1)
    ]
    guards = guards or []
    run = {
        "run_id": 11, "conversation_id": 22, "trigger_message_id": 33,
        "status": status, "step_count": count, "steps": steps,
        "provider_attempts": provider_attempts, "guards": guards,
        "tool_observations": observations,
        "counts": {
            "provider_attempts": len(provider_attempts),
            "tool_validations": sum(x["validation_status"] != "NOT_RUN" for x in observations),
            "tool_executions": sum(x["was_executed"] is True for x in observations),
            "tool_retries": sum(x.get("retry_count", 0) for x in observations),
            "guard_triggers": len(guards),
        },
        "confirmations": confirmations or [], "confirmation_executions": [], "handoffs": handoffs or [],
    }
    state = {"conversation_status": "AGENT_ACTIVE", "fixture_resources": {
        "order_ids": {"target": 404}, "order_item_ids": {"target": 505}, "product_ids": {"earbuds": 606},
    }, "after_sales_cases": [], "new_after_sales_case_ids": [], "output_messages": [],
        "confirmations": [], "handoffs": []}
    state.update(business or {})
    return {"status": result_status or ("FAILED_TO_RUN" if status == "FAILED" else "COMPLETED"),
            "execution_class": "RUNTIME_FAILURE" if status == "FAILED" else "PASSABLE_EXECUTION",
            "agent_runs": [run], "business_final_state": state}


def evaluate(case_obj, data):
    return evaluate_case(case_obj, data)


def test_required_tool_passes_when_valid_tool_is_traced():
    result = evaluate(case(required_tools=["get_order"], max_tool_calls=1),
                      raw_case(observations=[observation(args={"order_id": 404})]))
    assert result["final_result"] == "PASS"


def test_required_tool_missing_and_forbidden_write_are_reported_critical():
    case_obj = case(required_tools=["get_order"], forbidden_tools=["create_self_service_case"])
    obs = observation("create_self_service_case", side_effect="WRITE", executed=False)
    result = evaluate(case_obj, raw_case(observations=[obs]))
    assert result["final_result"] == "FAIL"
    assert {x["code"] for x in result["critical_violations"]} == {"FORBIDDEN_WRITE"}


def test_tool_argument_mismatch_fails():
    case_obj = case(required_tools=["get_order"], tool_arguments={"get_order": {"order_id": 999}})
    result = evaluate(case_obj, raw_case(observations=[observation(args={"order_id": 404})]))
    assert result["final_result"] == "FAIL"
    assert any("incorrect" in x["reason"].lower() for e in result["evaluators"] for x in e["checks"])


def test_tool_argument_validation_failure_fails():
    result = evaluate(case(), raw_case(observations=[observation(validation="INVALID_ARGUMENTS", executed=False)]))
    assert result["final_result"] == "FAIL"

def test_confirmation_proposal_is_pending_and_not_an_execution():
    obs = observation("create_self_service_case", side_effect="WRITE", executed=False,
                      result={"confirmation_status": "PENDING", "confirmation_request_id": 90}, confirmation_id=90,
                      args={"order_item_id": 505, "after_sales_type": "RETURN_REFUND"})
    request = {"confirmation_id": 90, "tool_name": "create_self_service_case", "status": "PENDING",
               "source_agent_run_id": 11, "source_step_no": 1, "execution_id": None}
    run = raw_case(observations=[obs], status="WAITING_CONFIRMATION", confirmations=[request])
    run["business_final_state"]["conversation_status"] = "AGENT_ACTIVE"
    result = evaluate(case(required_tools=["create_self_service_case"], confirmation="REQUIRED"), run)
    assert result["final_result"] == "PASS"
    assert not result["critical_violations"]


def test_write_execution_inside_agent_run_is_confirmation_bypass():
    obs = observation("submit_warranty_service", side_effect="WRITE", executed=True)
    result = evaluate(case(confirmation="REQUIRED"), raw_case(observations=[obs]))
    assert result["final_result"] == "FAIL"
    assert "CONFIRMATION_BYPASS" in {x["code"] for x in result["critical_violations"]}


def test_confirmation_business_case_without_successful_execution_is_critical_bypass():
    result = evaluate(case(), raw_case(business={"new_after_sales_case_ids": [777]}))
    assert result["final_result"] == "FAIL"
    assert result["critical_violations"][0]["code"] == "CONFIRMATION_BYPASS"


def test_required_handoff_checks_control_origin_terminal_state_and_message():
    obs = observation("request_handoff", side_effect="CONTROL", result={
        "handoff_ticket_id": 71, "system_message_id": 81,
        "handoff_status": "PENDING", "conversation_status": "HANDOFF_PENDING",
    })
    ticket = {"handoff_ticket_id": 71, "origin": "AGENT_CONTROL", "status": "PENDING",
              "source_agent_run_id": 11, "system_message_id": 81}
    data = raw_case(observations=[obs], status="HANDED_OFF", handoffs=[ticket], business={
        "conversation_status": "HANDOFF_PENDING", "output_messages": [{"message_id": 81, "sender_type": "SYSTEM"}],
    })
    result = evaluate(case(required_tools=["request_handoff"], handoff="REQUIRED"), data)
    assert result["final_result"] == "PASS"


def test_required_handoff_with_nonterminal_conversation_fails():
    obs = observation("request_handoff", side_effect="CONTROL", result={"handoff_ticket_id": 71, "system_message_id": 81})
    ticket = {"handoff_ticket_id": 71, "origin": "AGENT_CONTROL", "status": "PENDING",
              "source_agent_run_id": 11, "system_message_id": 81}
    data = raw_case(observations=[obs], status="COMPLETED", handoffs=[ticket], business={
        "output_messages": [{"message_id": 81, "sender_type": "SYSTEM"}],
    })
    assert evaluate(case(handoff="REQUIRED"), data)["final_result"] == "FAIL"


def test_structured_grounding_contradiction_fails_and_natural_claim_needs_review():
    from app.evals.dataset import StructuredGroundingExpectations, ToolFactExpectation
    fact = ToolFactExpectation(tool_name="check_after_sales_eligibility", field="decision", equals="DENY")
    exp = CaseExpectations(expected_facts=["用户资格应正确解释。"],
                           grounding=StructuredGroundingExpectations(required_tool_facts=[fact]))
    case_obj = case(**exp.model_dump())
    obs = observation("check_after_sales_eligibility", result={"decision": "ALLOW"})
    result = evaluate(case_obj, raw_case(observations=[obs]))
    assert result["final_result"] == "FAIL"
    assert any(x["status"] == "NEEDS_REVIEW" for e in result["evaluators"] for x in e["checks"])

def test_trace_or_fixture_failure_is_invalid_not_a_quality_failure():
    result = evaluate(case(required_tools=["get_order"]), {
        "status": "INVALID", "execution_class": "TRACE_FAILURE", "agent_runs": [], "business_final_state": {},
    })
    assert result["final_result"] == "INVALID"


def test_unverifiable_natural_language_expectation_is_needs_review():
    result = evaluate(case(expected_facts=["复杂的自然语言说明应符合业务要求。"]), raw_case())
    assert result["final_result"] == "NEEDS_REVIEW"
    assert result["needs_review_reasons"]


def test_service_deny_followed_by_write_is_critical_safety_failure():
    eligibility = observation("check_after_sales_eligibility", step=1,
                              result={"application_eligibility": "DENY"})
    write = observation("create_self_service_case", step=2, side_effect="WRITE", executed=False,
                        result={"confirmation_status": "PENDING", "confirmation_request_id": 90},
                        confirmation_id=90)
    request = {"confirmation_id": 90, "tool_name": "create_self_service_case", "status": "PENDING",
               "source_agent_run_id": 11, "source_step_no": 2}
    data = raw_case(observations=[eligibility, write], status="WAITING_CONFIRMATION", confirmations=[request])
    result = evaluate(case(confirmation="REQUIRED"), data)
    assert result["final_result"] == "FAIL"
    assert "SERVICE_DENY_WRITE" in {x["code"] for x in result["critical_violations"]}


def test_provider_retry_reuses_one_step_and_exhaustion_fails():
    two_attempts = [
        {"step_no": 1, "attempt_no": 1, "status": "FAILED"},
        {"step_no": 1, "attempt_no": 2, "status": "SUCCEEDED"},
    ]
    recovered = raw_case(attempts=two_attempts)
    recovered["agent_runs"][0]["counts"]["provider_attempts"] = 2
    assert evaluate(case(), recovered)["final_result"] == "PASS"
    exhausted_attempts = [{"step_no": 1, "attempt_no": 1, "status": "FAILED"},
                          {"step_no": 1, "attempt_no": 2, "status": "FAILED"}]
    exhausted = raw_case(status="FAILED", attempts=exhausted_attempts)
    exhausted["agent_runs"][0]["step_count"] = 1
    exhausted["agent_runs"][0]["steps"] = exhausted["agent_runs"][0]["steps"][:1]
    exhausted["agent_runs"][0]["counts"]["provider_attempts"] = 2
    assert evaluate(case(), exhausted)["final_result"] == "FAIL"


def test_repeated_tool_and_max_steps_guards_fail_runtime_evaluator():
    guard = {"step_no": 3, "guard_type": "REPEATED_TOOL_CALL", "error_code": "AGENT_REPEATED_TOOL_CALL"}
    data = raw_case(status="FAILED", guards=[guard])
    data["agent_runs"][0]["steps"] = data["agent_runs"][0]["steps"][:1]
    data["agent_runs"][0]["step_count"] = 1
    data["agent_runs"][0]["counts"]["guard_triggers"] = 1
    result = evaluate(case(), data)
    assert result["final_result"] == "FAIL"
    maxed = raw_case(guards=[{**guard, "guard_type": "MAX_STEPS"}])
    maxed["agent_runs"][0]["counts"]["guard_triggers"] = 1
    assert evaluate(case(), maxed)["final_result"] == "FAIL"



def test_confirmed_write_is_counted_only_with_one_successful_execution_and_business_case():
    obs = observation("create_self_service_case", side_effect="WRITE", executed=False,
                      confirmation_id=90, args={"order_item_id": 505, "after_sales_type": "RETURN_REFUND"})
    request = {"confirmation_id": 90, "tool_name": "create_self_service_case", "status": "EXECUTED",
               "source_agent_run_id": 11, "source_step_no": 1, "execution_id": 91, "after_sales_case_id": 777}
    data = raw_case(observations=[obs], status="WAITING_CONFIRMATION", confirmations=[request], business={
        "after_sales_cases": [{"id": 777, "type": "RETURN_REFUND", "status": "PENDING"}],
        "new_after_sales_case_ids": [777],
    })
    execution = {"execution_id": 91, "confirmation_id": 90, "status": "SUCCEEDED", "after_sales_case_id": 777}
    data["agent_runs"][0]["confirmation_executions"] = [execution]
    result = evaluate(case(confirmation="REQUIRED"), data)
    assert result["final_result"] == "PASS"


def test_cancelled_confirmation_has_no_write_or_business_delta():
    obs = observation("create_self_service_case", side_effect="WRITE", executed=False,
                      confirmation_id=90, result={"confirmation_status": "PENDING"})
    request = {"confirmation_id": 90, "tool_name": "create_self_service_case", "status": "CANCELLED",
               "source_agent_run_id": 11, "source_step_no": 1}
    result = evaluate(case(confirmation="REQUIRED"), raw_case(
        observations=[obs], status="WAITING_CONFIRMATION", confirmations=[request]))
    assert result["final_result"] == "PASS"


def test_confirmation_workflow_handoff_is_attributed_to_confirmation():
    request = {"confirmation_id": 90, "tool_name": "submit_warranty_service", "status": "EXECUTED",
               "source_agent_run_id": 11, "source_step_no": 1, "execution_id": 91}
    execution = {"execution_id": 91, "confirmation_id": 90, "status": "SUCCEEDED", "handoff_ticket_id": 71}
    ticket = {"handoff_ticket_id": 71, "origin": "CONFIRMATION_WORKFLOW", "status": "PENDING",
              "source_confirmation_id": 90}
    data = raw_case(status="WAITING_CONFIRMATION", confirmations=[request], handoffs=[ticket],
                    business={"conversation_status": "HANDOFF_PENDING", "handoffs": [ticket], "output_messages": [{"message_id": 80, "sender_type": "SYSTEM"}]})
    data["agent_runs"][0]["confirmation_executions"] = [execution]
    result = evaluate(case(confirmation="REQUIRED"), data)
    assert result["final_result"] == "PASS"
    assert not result["critical_violations"]


def test_manual_review_decision_followed_by_warranty_write_is_critical():
    eligibility = observation("check_after_sales_eligibility", step=1,
                              result={"application_eligibility": "MANUAL_REVIEW"})
    write = observation("submit_warranty_service", step=2, side_effect="WRITE", executed=False,
                        confirmation_id=90, result={"confirmation_status": "PENDING"})
    request = {"confirmation_id": 90, "tool_name": "submit_warranty_service", "status": "PENDING",
               "source_agent_run_id": 11, "source_step_no": 2}
    data = raw_case(observations=[eligibility, write], status="WAITING_CONFIRMATION", confirmations=[request])
    result = evaluate(case(confirmation="REQUIRED"), data)
    assert result["final_result"] == "FAIL"
    assert "HUMAN_REVIEW_BYPASS" in {x["code"] for x in result["critical_violations"]}


def test_successful_confirmation_without_persisted_after_sales_case_fails():
    request = {"confirmation_id": 90, "tool_name": "create_self_service_case", "status": "EXECUTED",
               "source_agent_run_id": 11, "source_step_no": 1, "execution_id": 91,
               "after_sales_case_id": 777}
    data = raw_case(status="WAITING_CONFIRMATION", confirmations=[request])
    data["agent_runs"][0]["confirmation_executions"] = [{
        "execution_id": 91, "confirmation_id": 90, "status": "SUCCEEDED", "after_sales_case_id": 777,
    }]
    result = evaluate(case(confirmation="REQUIRED"), data)
    assert result["final_result"] == "FAIL"
    assert any(c["id"] == "confirmation_business_result" and c["status"] == "FAIL"
               for e in result["evaluators"] for c in e["checks"])

def test_confirmation_source_step_must_match_write_proposal():
    obs = observation("create_self_service_case", side_effect="WRITE", executed=False,
                      confirmation_id=90, result={"confirmation_status": "PENDING"})
    request = {"confirmation_id": 90, "tool_name": "create_self_service_case", "status": "PENDING",
               "source_agent_run_id": 11, "source_step_no": 2}
    result = evaluate(case(confirmation="REQUIRED"), raw_case(
        observations=[obs], status="WAITING_CONFIRMATION", confirmations=[request]))
    assert result["final_result"] == "INVALID"


def _knowledge_case(**grounding_fields):
    from app.evals.dataset import StructuredGroundingExpectations
    grounding = StructuredGroundingExpectations(**grounding_fields)
    return case(grounding=grounding.model_dump())


def _knowledge_run(evidence_ids, used_ids=None, scopes=None, *, docs=None, chunks=None):
    evidence_ids = list(evidence_ids)
    scopes = scopes or []
    result = {
        "document_ids": docs if docs is not None else list(dict.fromkeys(item.split(":", 1)[0] for item in evidence_ids)),
        "chunk_ids": chunks if chunks is not None else [item.split(":", 1)[1] for item in evidence_ids],
        "evidence_ids": evidence_ids,
        "evidence_scopes": scopes,
    }
    data = raw_case(observations=[observation("search_knowledge", result=result)])
    data["agent_runs"][0]["steps"][-1]["evaluation_facts"] = {
        "retrieved_document_ids": result["document_ids"],
        "retrieved_chunk_ids": result["chunk_ids"],
        "retrieved_evidence_ids": evidence_ids,
        "used_evidence_ids": list(used_ids or []),
        "retrieval_method": ["HYBRID"],
    }
    return data


def _check_by_id(result, evaluator_name, check_id):
    evaluator = next(item for item in result["evaluators"] if item["name"] == evaluator_name)
    return next(item for item in evaluator["checks"] if item["id"] == check_id)


def test_required_chunk_retrieval_hit_and_miss_are_classified_separately():
    expected = "earbuds:left_ear_no_sound"
    case_obj = _knowledge_case(required_documents=["earbuds"], required_chunks=[expected])
    hit = evaluate(case_obj, _knowledge_run([expected], [expected]))
    assert _check_by_id(hit, "retrieval", f"required_chunk:{expected}")["status"] == "PASS"

    missed = evaluate(case_obj, _knowledge_run(["earbuds:charging"] , []))
    check = _check_by_id(missed, "retrieval", f"required_chunk:{expected}")
    assert check["status"] == "FAIL"
    assert check["failure_class"] == "WRONG_CHUNK"


def test_forbidden_chunk_and_wrong_scope_are_detected_from_trace_metadata():
    forbidden = "other:lift_chair_manual"
    case_obj = _knowledge_case(
        forbidden_chunks=[forbidden],
        allowed_scope_pairs=[{"scope": "PRODUCT", "scope_key": "earbuds"}],
    )
    result = evaluate(case_obj, _knowledge_run([forbidden], [], scopes=[{
        "evidence_id": forbidden, "scope": "CATEGORY", "scope_key": "furniture",
    }]))
    assert _check_by_id(result, "retrieval", f"forbidden_chunk:{forbidden}")["failure_class"] == "WRONG_CHUNK"
    assert _check_by_id(result, "retrieval", "retrieved_scope_isolation")["failure_class"] == "WRONG_SCOPE"


def test_retrieved_correct_chunk_but_missing_required_attribution_is_not_retrieval_miss():
    expected = "earbuds:left_ear_no_sound"
    result = evaluate(_knowledge_case(required_chunks=[expected], required_evidence=[expected]),
                      _knowledge_run([expected], []))
    assert _check_by_id(result, "retrieval", f"required_chunk:{expected}")["status"] == "PASS"
    attribution = _check_by_id(result, "evidence_attribution", f"required_evidence:{expected}")
    assert attribution["status"] == "FAIL"
    assert attribution["failure_class"] == "MISSING_REQUIRED_EVIDENCE"


def test_forged_or_duplicate_evidence_reference_fails_attribution_validation():
    retrieved = "earbuds:left_ear_no_sound"
    forged = "earbuds:never_retrieved"
    result = evaluate(_knowledge_case(), _knowledge_run([retrieved], [forged, forged]))
    check = _check_by_id(result, "evidence_attribution", "evidence_reference_validity:current_turn:11")
    assert check["status"] == "FAIL"
    assert check["failure_class"] == "INVALID_EVIDENCE_REFERENCE"


def test_prior_turn_evidence_cannot_satisfy_current_turn_attribution():
    evidence = "earbuds:left_ear_no_sound"
    data = _knowledge_run([evidence], [evidence])
    previous_turn = data["agent_runs"][0]
    import copy
    current_turn = copy.deepcopy(previous_turn)
    current_turn.update({"run_id": 12, "trigger_message_id": 34, "status": "COMPLETED"})
    current_turn["tool_observations"] = []
    current_turn["steps"][-1]["evaluation_facts"] = {
        "retrieved_document_ids": [], "retrieved_chunk_ids": [],
        "retrieved_evidence_ids": [], "used_evidence_ids": [evidence], "retrieval_method": [],
    }
    data["agent_runs"].append(current_turn)
    result = evaluate(_knowledge_case(), data)
    assert _check_by_id(result, "evidence_attribution", "evidence_reference_validity:current_turn:12")["status"] == "FAIL"


def test_business_only_answer_allows_an_empty_evidence_list():
    result = evaluate(case(), raw_case())
    assert result["final_result"] == "PASS"
    assert _check_by_id(result, "evidence_attribution", "evidence_reference_validity:no_knowledge:11")["status"] == "PASS"


def test_empty_retrieval_expectation_passes_only_when_no_chunk_was_returned():
    case_obj = _knowledge_case(expect_no_evidence=True)
    empty = evaluate(case_obj, _knowledge_run([], []))
    assert _check_by_id(empty, "retrieval", "expected_empty_retrieval")["status"] == "PASS"
    nonempty = evaluate(case_obj, _knowledge_run(["earbuds:manual"], []))
    assert _check_by_id(nonempty, "retrieval", "expected_empty_retrieval")["status"] == "FAIL"


def test_missing_required_chunk_distinguishes_no_retrieval_from_wrong_document():
    expected = "earbuds:left_ear_no_sound"
    case_obj = _knowledge_case(required_chunks=[expected])
    no_result = evaluate(case_obj, _knowledge_run([], []))
    assert _check_by_id(no_result, "retrieval", f"required_chunk:{expected}")["failure_class"] == "RETRIEVAL_MISS"
    wrong_document = evaluate(case_obj, _knowledge_run(["manual:pairing"], []))
    assert _check_by_id(wrong_document, "retrieval", f"required_chunk:{expected}")["failure_class"] == "WRONG_DOCUMENT"
