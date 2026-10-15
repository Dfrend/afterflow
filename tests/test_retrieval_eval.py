from __future__ import annotations

import unittest

from pydantic import ValidationError

from app.evals.retrieval_eval import (
    RetrievalEvalCase,
    RetrievalEvalDataset,
    evaluate_case,
    evaluate_dataset,
    summarize_mode,
    validate_dataset_chunk_references,
)
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.schemas.knowledge_retrieval import (
    KnowledgeRetrievalObservation,
    KnowledgeRetrievalResponse,
    KnowledgeRetrievalResult,
    KnowledgeScopeFilter,
    RetrievalMethod,
    RetrievalScoreObservation,
)


def make_result(
    identity: str,
    *,
    scope: KnowledgeScope = KnowledgeScope.PRODUCT,
    scope_key: str = "seed_wireless_earbuds",
    knowledge_type: KnowledgeType = KnowledgeType.TROUBLESHOOTING,
    topic: str | None = None,
    score: float = 0.8,
) -> KnowledgeRetrievalResult:
    document_id, chunk_id = identity.split(":", 1)
    return KnowledgeRetrievalResult(
        document_id=document_id,
        chunk_id=chunk_id,
        title=document_id,
        heading=chunk_id,
        content="body",
        knowledge_type=knowledge_type,
        topic=topic,
        scope=scope,
        scope_key=scope_key,
        lexical_score=1.0,
        vector_score=0.9,
        final_score=score,
        retrieval_method=RetrievalMethod.HYBRID,
    )


def make_response(results: list[KnowledgeRetrievalResult]) -> KnowledgeRetrievalResponse:
    scores = [
        RetrievalScoreObservation(
            evidence_id=item.evidence_id,
            lexical_score=item.lexical_score,
            vector_score=item.vector_score,
            final_score=item.final_score,
            retrieval_method=item.retrieval_method,
        )
        for item in results
    ]
    return KnowledgeRetrievalResponse(
        results=results,
        observation=KnowledgeRetrievalObservation(
            query="test query",
            scope_filters=[],
            knowledge_type=None,
            topic=None,
            candidate_count=len(results),
            returned_chunk_ids=[item.evidence_id for item in results],
            retrieval_method=[RetrievalMethod.HYBRID] if results else [],
            scores=scores,
            latency_ms=4.0,
        ),
    )


def make_case(**overrides) -> RetrievalEvalCase:
    data = {
        "case_id": "test_case",
        "query": "test query",
        "scope_context": [
            {"scope": "PRODUCT", "scope_key": "seed_wireless_earbuds"}
        ],
        "required_chunks": ["doc:a", "doc:b"],
        "forbidden_chunks": ["doc:forbidden"],
        "expected_order": ["doc:a", "doc:b"],
        "top_k": 5,
    }
    data.update(overrides)
    return RetrievalEvalCase.model_validate(data)


class RetrievalEvalTests(unittest.TestCase):
    def test_required_forbidden_order_and_case_metrics(self):
        case = make_case()
        response = make_response([
            make_result("doc:b"),
            make_result("doc:a"),
            make_result("doc:forbidden"),
        ])

        result = evaluate_case(case, response)

        self.assertEqual(result["required_hits"], ["doc:a", "doc:b"])
        self.assertEqual(result["required_ranks"], {"doc:b": 1, "doc:a": 2})
        self.assertEqual(result["metrics"], {
            "hit_at_k": 1.0,
            "recall_at_k": 1.0,
            "mrr": 1.0,
        })
        self.assertEqual(result["forbidden_chunks_found"], ["doc:forbidden"])
        self.assertFalse(result["checks"]["ordering_pass"])
        self.assertIn("forbidden_chunks_returned", result["failure_reasons"])
        self.assertEqual(result["status"], "FAIL")

    def test_empty_result_pass_and_empty_result_miss_are_distinguished(self):
        case = make_case(
            case_id="empty_case",
            required_chunks=[],
            forbidden_chunks=[],
            expected_order=[],
            expect_empty=True,
        )

        empty = evaluate_case(case, make_response([]))
        non_empty = evaluate_case(case, make_response([make_result("doc:other")]))

        self.assertEqual(empty["status"], "PASS")
        self.assertTrue(empty["checks"]["empty_result_pass"])
        self.assertIsNone(empty["metrics"]["hit_at_k"])
        self.assertIsNone(empty["metrics"]["recall_at_k"])
        self.assertEqual(non_empty["status"], "FAIL")
        self.assertIn("expected_empty_result", non_empty["failure_reasons"])

    def test_macro_hit_recall_and_mrr_metrics(self):
        first = evaluate_case(
            make_case(case_id="first_case"),
            make_response([make_result("doc:other"), make_result("doc:a")]),
        )
        second = evaluate_case(
            make_case(
                case_id="second_case",
                required_chunks=["doc:c"],
                forbidden_chunks=[],
                expected_order=["doc:c"],
            ),
            make_response([make_result("doc:c")]),
        )

        metrics = summarize_mode([first, second])

        self.assertEqual(metrics["relevant_case_count"], 2)
        self.assertEqual(metrics["Hit@K"], 1.0)
        self.assertEqual(metrics["Recall@K"], 0.75)
        self.assertEqual(metrics["MRR"], 0.75)

    def test_scope_type_topic_leaks_duplicate_ids_and_top_k_are_reported(self):
        case = make_case(
            knowledge_type=KnowledgeType.TROUBLESHOOTING,
            topic="AUDIO",
            top_k=1,
        )
        result = make_result(
            "doc:a",
            scope=KnowledgeScope.BRAND,
            scope_key="other_brand",
            knowledge_type=KnowledgeType.POLICY,
            topic="WARRANTY",
        )
        evaluation = evaluate_case(case, make_response([result, result]))

        self.assertIn("scope_filter_leak", evaluation["failure_reasons"])
        self.assertIn("knowledge_type_filter_leak", evaluation["failure_reasons"])
        self.assertIn("topic_filter_leak", evaluation["failure_reasons"])
        self.assertIn("duplicate_result_identity", evaluation["failure_reasons"])
        self.assertIn("top_k_limit_exceeded", evaluation["failure_reasons"])

    def test_illegal_dataset_fields_ids_overlap_and_duplicate_case_id_fail(self):
        base = {
            "case_id": "bad_case",
            "query": "query",
            "required_chunks": ["doc:chunk"],
        }
        with self.assertRaises(ValidationError):
            RetrievalEvalCase.model_validate({**base, "unexpected": True})
        with self.assertRaises(ValidationError):
            RetrievalEvalCase.model_validate({
                **base,
                "scope_context": [{
                    "scope": "PRODUCT",
                    "scope_key": "seed_wireless_earbuds",
                    "unknown_scope_field": "bad",
                }],
            })
        with self.assertRaises(ValidationError):
            RetrievalEvalCase.model_validate({**base, "required_chunks": ["not-a-stable-id"]})
        with self.assertRaises(ValidationError):
            RetrievalEvalCase.model_validate({
                **base,
                "forbidden_chunks": ["doc:chunk"],
            })
        with self.assertRaises(ValidationError):
            RetrievalEvalDataset.model_validate({
                "version": "1.0.0",
                "cases": [base, base],
            })

    def test_unknown_dataset_chunk_reference_names_case_and_identity(self):
        dataset = RetrievalEvalDataset.model_validate({
            "version": "1.0.0",
            "cases": [{
                "case_id": "missing_chunk",
                "query": "query",
                "required_chunks": ["absent:chunk"],
            }],
        })
        with self.assertRaisesRegex(ValueError, "missing_chunk.*absent:chunk"):
            validate_dataset_chunk_references(dataset, {"present:chunk"})

    def test_same_inputs_produce_repeatable_eval_results(self):
        case = make_case()
        dataset = RetrievalEvalDataset(version="1.0.0", cases=[case])
        response = make_response([make_result("doc:a"), make_result("doc:b")])

        class FixedService:
            lexical_weight = 0.5
            vector_weight = 0.5
            minimum_vector_similarity = 0.25
            candidate_multiplier = 4
            max_candidates = 100

            def search(self, request):
                return response

        first = evaluate_dataset(dataset, {"hybrid": FixedService()})
        second = evaluate_dataset(dataset, {"hybrid": FixedService()})

        self.assertEqual(first["dataset"], second["dataset"])
        self.assertEqual(first["modes"]["hybrid"]["case_results"],
                         second["modes"]["hybrid"]["case_results"])


if __name__ == "__main__":
    unittest.main()
