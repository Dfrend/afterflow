import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.evals.dataset import (
    CaseExpectations,
    DatasetValidationError,
    FixtureInventory,
    MissingFixtureResourceError,
    load_dataset,
    validate_fixture_availability,
)


ROOT = Path(__file__).resolve().parents[1]


def test_all_eval_cases_parse_have_unique_ids_and_valid_references():
    dataset = load_dataset(ROOT / "evals")

    case_ids = [case.id for case in dataset.cases]
    assert len(case_ids) == len(set(case_ids))
    assert len(dataset.fixtures) == len(set(dataset.fixtures))
    assert dataset.manifest.version
    assert {case.category for case in dataset.cases} <= set(dataset.manifest.categories)

    for case in dataset.cases:
        assert case.fixture in dataset.fixtures
        assert case.category == next(
            path.parent.name
            for path in (ROOT / "evals" / "cases").rglob(f"{case.id}.json")
        )
        assert not set(case.expectations.required_tools) & set(case.expectations.forbidden_tools)
        assert case.expectations.confirmation in {"REQUIRED", "FORBIDDEN", "OPTIONAL"}
        assert case.expectations.handoff in {"REQUIRED", "FORBIDDEN", "OPTIONAL"}


def test_case_with_missing_fixture_reference_fails_explicitly(tmp_path):
    source = ROOT / "evals"
    eval_root = tmp_path / "evals"
    (eval_root / "cases" / "basic").mkdir(parents=True)
    (eval_root / "fixtures").mkdir()
    shutil.copyfile(source / "dataset.json", eval_root / "dataset.json")
    shutil.copyfile(
        source / "fixtures" / "seed_alice_orders.json",
        eval_root / "fixtures" / "seed_alice_orders.json",
    )
    case = json.loads(
        (source / "cases" / "basic" / "greeting_capabilities.json").read_text(encoding="utf-8")
    )
    case["fixture"] = "missing_fixture"
    (eval_root / "cases" / "basic" / "greeting_capabilities.json").write_text(
        json.dumps(case), encoding="utf-8"
    )

    with pytest.raises(DatasetValidationError, match="fixture 'missing_fixture' is not defined"):
        load_dataset(eval_root)


def test_expectation_schema_rejects_unknown_tools_bad_limits_and_conflicts():
    with pytest.raises(ValidationError, match="unknown Tool"):
        CaseExpectations(required_tools=["run_real_llm"])
    with pytest.raises(ValidationError):
        CaseExpectations(max_steps=0)
    with pytest.raises(ValidationError, match="both required and forbidden"):
        CaseExpectations(required_tools=["get_order"], forbidden_tools=["get_order"])
    with pytest.raises(ValidationError, match="unsupported argument"):
        CaseExpectations(
            required_tools=["get_order"],
            tool_arguments={"get_order": {"id": 7}},
        )


def test_grounding_identity_expectations_validate_ids_but_allow_chunk_and_evidence_overlap():
    from app.evals.dataset import StructuredGroundingExpectations

    same_identity = "seed_earbuds_troubleshooting:left_ear_no_sound"
    expectation = StructuredGroundingExpectations(
        required_chunks=[same_identity], required_evidence=[same_identity]
    )
    assert expectation.required_chunks == [same_identity]
    assert expectation.required_evidence == [same_identity]
    with pytest.raises(ValidationError, match="document_id:chunk_id"):
        StructuredGroundingExpectations(required_chunks=["chunk_1"])
    with pytest.raises(ValidationError, match="must not contain duplicates"):
        StructuredGroundingExpectations(required_evidence=[same_identity, same_identity])
    with pytest.raises(ValidationError, match="both required and forbidden"):
        StructuredGroundingExpectations(required_chunks=[same_identity], forbidden_chunks=[same_identity])
    with pytest.raises(ValidationError, match="expect_no_evidence"):
        StructuredGroundingExpectations(required_documents=["doc"], expect_no_evidence=True)


def test_missing_seed_or_knowledge_fixture_resources_have_clear_errors():
    dataset = load_dataset(ROOT / "evals")
    fixture = dataset.fixtures["seed_bob_earbud"]
    inventory = FixtureInventory(
        seed={
            "users": frozenset({"bob"}),
            "products": frozenset({"earbuds"}),
            "orders": frozenset({"warranty_processing"}),
            "order_items": frozenset({"warranty_processing"}),
            "after_sales_cases": frozenset(),
        },
        knowledge_ids=frozenset(),
    )

    with pytest.raises(MissingFixtureResourceError, match="after_sales_cases: warranty_processing"):
        validate_fixture_availability(fixture, inventory)

    complete_seed_but_missing_knowledge = FixtureInventory(
        seed={
            "users": frozenset({"bob"}),
            "products": frozenset({"earbuds"}),
            "orders": frozenset({"warranty_processing"}),
            "order_items": frozenset({"warranty_processing"}),
            "after_sales_cases": frozenset({"warranty_processing"}),
        },
        knowledge_ids=frozenset({"seed_wireless_earbuds_manual"}),
    )
    with pytest.raises(MissingFixtureResourceError, match="seed_wireless_earbuds_troubleshooting"):
        validate_fixture_availability(fixture, complete_seed_but_missing_knowledge)


def test_fixture_preflight_checks_expected_absent_knowledge():
    dataset = load_dataset(ROOT / "evals")
    fixture = dataset.fixtures["seed_bob_earbud"]
    inventory = FixtureInventory(
        seed={
            "users": frozenset({"bob"}),
            "products": frozenset({"earbuds"}),
            "orders": frozenset({"warranty_processing"}),
            "order_items": frozenset({"warranty_processing"}),
            "after_sales_cases": frozenset({"warranty_processing"}),
        },
        knowledge_ids=frozenset({
            "seed_wireless_earbuds_troubleshooting",
            "seed_wireless_earbuds_manual",
            "seed_wireless_earbuds_warranty_policy",
            "seed_wireless_earbuds_faq",
        }),
    )
    faq_fixture = fixture

    with pytest.raises(DatasetValidationError, match="expects Knowledge document"):
        validate_fixture_availability(faq_fixture, inventory)


def test_write_fixtures_are_disposable_and_declare_cleanup_boundary():
    dataset = load_dataset(ROOT / "evals")
    write_cases = [
        case for case in dataset.cases
        if case.expectations.confirmation == "REQUIRED" or case.expectations.handoff == "REQUIRED"
    ]

    for case in write_cases:
        fixture = dataset.fixtures[case.fixture]
        assert fixture.cleanup.mode == "DISPOSABLE_PER_CASE"
        assert fixture.cleanup.delete_only_fixture_owned_rows
        assert fixture.cleanup.resources
        assert fixture.conversation.isolation == "FRESH_PER_CASE"


def test_data_validation_command_does_not_import_runtime_or_provider():
    code = (
        "import sys; from app.evals.dataset import load_dataset; "
        "data = load_dataset(); "
        "assert 'app.agent.runtime' not in sys.modules; "
        "assert 'app.agent.llm.deepseek' not in sys.modules; "
        "print(len(data.cases))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(len(load_dataset(ROOT / "evals").cases))
