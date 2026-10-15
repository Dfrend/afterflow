"""Load and validate the versioned Eval Case and Fixture data.

This module validates data only. It does not import or start Agent Runtime,
Provider, Tool, database, or evaluation execution code.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, field_validator, model_validator

DEFAULT_DATASET_ROOT = Path(__file__).resolve().parents[2] / "evals"
CATEGORIES = frozenset({
    "basic", "order", "product", "eligibility", "knowledge", "troubleshooting",
    "confirmation", "warranty", "handoff", "failure", "safety",
})
KNOWN_TOOLS = frozenset({
    "list_user_orders", "get_order", "get_product", "list_after_sales_cases",
    "get_after_sales_case", "check_after_sales_eligibility", "get_related_knowledge",
    "search_knowledge",
    "create_self_service_case", "submit_warranty_service", "request_handoff",
})
KNOWN_TOOL_ARGUMENTS = {
    "list_user_orders": frozenset(),
    "get_order": frozenset({"order_id"}),
    "get_product": frozenset({"product_id"}),
    "list_after_sales_cases": frozenset(),
    "get_after_sales_case": frozenset({"case_id"}),
    "check_after_sales_eligibility": frozenset({"order_item_id", "after_sales_type"}),
    "get_related_knowledge": frozenset({"product_id", "order_item_id", "knowledge_type", "topic"}),
    "search_knowledge": frozenset({"query", "knowledge_type", "topic", "top_k", "search_scope"}),
    "create_self_service_case": frozenset({"order_item_id", "after_sales_type", "reason"}),
    "submit_warranty_service": frozenset({"order_item_id", "reason", "handoff_summary"}),
    "request_handoff": frozenset({"reason", "summary"}),
}
RESOURCE_KINDS = ("users", "products", "orders", "order_items", "after_sales_cases")
CLEANUP_RESOURCES = frozenset({
    "user", "order", "order_items", "preexisting_after_sales_case", "after_sales_case", "after_sales_cases",
    "conversation", "conversations", "messages", "agent_runs", "agent_steps", "observations",
    "confirmations", "handoff_tickets",
})
RESOURCE_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
CASE_ID_PATTERN = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")


class DatasetValidationError(ValueError):
    """The Eval Dataset contains invalid or incomplete versioned data."""


class MissingFixtureResourceError(DatasetValidationError):
    """A Seed or Knowledge resource declared by a Fixture is unavailable."""


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DatasetManifest(StrictModel):
    version: str = Field(min_length=1)
    categories: list[str]

    @field_validator("categories")
    @classmethod
    def categories_are_known_and_unique(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("categories must not contain duplicates")
        unknown = sorted(set(values).difference(CATEGORIES))
        missing = sorted(CATEGORIES.difference(values))
        if unknown or missing:
            raise ValueError(f"category set mismatch; unknown={unknown}, missing={missing}")
        return values


class ConversationInput(StrictModel):
    initial_status: Literal["AGENT_ACTIVE"] = "AGENT_ACTIVE"
    user_messages: list[str] = Field(min_length=1)

    @field_validator("user_messages")
    @classmethod
    def messages_must_not_be_blank(cls, messages: list[str]) -> list[str]:
        if any(not message.strip() for message in messages):
            raise ValueError("user_messages must contain non-blank text")
        return messages



STRUCTURED_TOOL_FACT_FIELDS = {
    "check_after_sales_eligibility": frozenset({
        "decision", "application_eligibility", "warranty_period_status",
    }),
    "get_related_knowledge": frozenset({"document_ids", "chunk_ids", "evidence_ids", "retrieval_method", "retrieval_methods", "knowledge_types"}),
    "search_knowledge": frozenset({"document_ids", "chunk_ids", "evidence_ids", "retrieval_method", "retrieval_methods", "knowledge_types"}),
    "list_user_orders": frozenset({"order_statuses", "warranty_providers", "warranty_months", "store_keys"}),
    "get_order": frozenset({"order_status", "warranty_providers", "warranty_months", "store_keys"}),
    "get_product": frozenset({"product_model", "knowledge_key"}),
    "list_after_sales_cases": frozenset({"case_types", "case_statuses"}),
    "get_after_sales_case": frozenset({"case_types", "case_statuses"}),
}


class ToolFactExpectation(StrictModel):
    tool_name: str
    field: str
    equals: JsonValue

    @model_validator(mode="after")
    def field_is_available_from_tool(self) -> ToolFactExpectation:
        if self.tool_name not in KNOWN_TOOLS:
            raise ValueError(f"unknown Tool name: {self.tool_name}")
        if self.field not in STRUCTURED_TOOL_FACT_FIELDS.get(self.tool_name, frozenset()):
            raise ValueError(f"unsupported structured fact {self.tool_name}.{self.field}")
        return self


class ScopePairExpectation(StrictModel):
    scope: Literal["PLATFORM", "CATEGORY", "BRAND", "STORE", "PRODUCT"]
    scope_key: str = Field(min_length=1)

    @field_validator("scope_key")
    @classmethod
    def scope_key_is_nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("scope_key must not be blank")
        return value


class StructuredGroundingExpectations(StrictModel):
    required_tool_facts: list[ToolFactExpectation] = Field(default_factory=list)
    forbidden_tool_facts: list[ToolFactExpectation] = Field(default_factory=list)
    required_knowledge_ids: list[str] = Field(default_factory=list)
    forbidden_knowledge_ids: list[str] = Field(default_factory=list)
    required_documents: list[str] = Field(default_factory=list)
    required_chunks: list[str] = Field(default_factory=list)
    forbidden_chunks: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    forbidden_evidence: list[str] = Field(default_factory=list)
    allowed_scope_pairs: list[ScopePairExpectation] = Field(default_factory=list)
    expect_no_evidence: bool = False

    @field_validator("required_documents")
    @classmethod
    def document_ids_are_nonblank(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values):
            raise ValueError("document IDs must be non-blank")
        return values

    @field_validator("required_chunks", "forbidden_chunks", "required_evidence", "forbidden_evidence")
    @classmethod
    def evidence_ids_have_stable_identity(cls, values: list[str]) -> list[str]:
        if any(value.count(":") != 1 or any(not part for part in value.split(":")) for value in values):
            raise ValueError("chunk and evidence IDs must use document_id:chunk_id")
        return values

    @model_validator(mode="after")
    def facts_do_not_conflict(self) -> StructuredGroundingExpectations:
        required = {(item.tool_name, item.field, json.dumps(item.equals, sort_keys=True))
                    for item in self.required_tool_facts}
        forbidden = {(item.tool_name, item.field, json.dumps(item.equals, sort_keys=True))
                     for item in self.forbidden_tool_facts}
        if required.intersection(forbidden):
            raise ValueError("a structured Tool fact cannot be both required and forbidden")
        if set(self.required_knowledge_ids).intersection(self.forbidden_knowledge_ids):
            raise ValueError("a Knowledge ID cannot be both required and forbidden")
        for field_name in (
            "required_documents", "required_chunks", "forbidden_chunks",
            "required_evidence", "forbidden_evidence",
        ):
            values = getattr(self, field_name)
            if len(values) != len(set(values)):
                raise ValueError(f"{field_name} must not contain duplicates")
        if set(self.required_documents).intersection(self.required_knowledge_ids):
            raise ValueError("a document cannot be declared in both required_documents and required_knowledge_ids")
        if set(self.required_chunks).intersection(self.forbidden_chunks):
            raise ValueError("a Chunk cannot be both required and forbidden")
        if set(self.required_evidence).intersection(self.forbidden_evidence):
            raise ValueError("Evidence cannot be both required and forbidden")
        scope_pairs = [(item.scope, item.scope_key) for item in self.allowed_scope_pairs]
        if len(scope_pairs) != len(set(scope_pairs)):
            raise ValueError("allowed_scope_pairs must not contain duplicates")
        if self.expect_no_evidence and (self.required_documents or self.required_chunks or self.required_evidence):
            raise ValueError("expect_no_evidence cannot be combined with required Knowledge identities")
        return self


class CaseExpectations(StrictModel):
    required_tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list)
    tool_arguments: dict[str, dict[str, Any]] = Field(default_factory=dict)
    expected_facts: list[str] = Field(default_factory=list)
    forbidden_facts: list[str] = Field(default_factory=list)
    grounding: StructuredGroundingExpectations = Field(default_factory=StructuredGroundingExpectations)
    max_provider_attempts: int | None = Field(default=None, ge=1)
    max_provider_retries: int | None = Field(default=None, ge=0)
    confirmation: Literal["REQUIRED", "FORBIDDEN", "OPTIONAL"] = "OPTIONAL"
    handoff: Literal["REQUIRED", "FORBIDDEN", "OPTIONAL"] = "OPTIONAL"
    max_steps: int | None = Field(default=None, ge=1)
    max_tool_calls: int | None = Field(default=None, ge=0)

    @field_validator("required_tools", "forbidden_tools")
    @classmethod
    def tools_must_be_known_and_unique(cls, tools: list[str]) -> list[str]:
        if len(tools) != len(set(tools)):
            raise ValueError("tool lists must not contain duplicates")
        unknown = sorted(set(tools).difference(KNOWN_TOOLS))
        if unknown:
            raise ValueError(f"unknown Tool name(s): {', '.join(unknown)}")
        return tools

    @field_validator("expected_facts", "forbidden_facts")
    @classmethod
    def facts_must_be_nonblank(cls, facts: list[str]) -> list[str]:
        if any(not fact.strip() for fact in facts):
            raise ValueError("fact expectations must be non-blank strings")
        return facts

    @model_validator(mode="after")
    def consistent_tool_expectations(self) -> CaseExpectations:
        overlap = set(self.required_tools).intersection(self.forbidden_tools)
        if overlap:
            raise ValueError(f"tools cannot be both required and forbidden: {sorted(overlap)}")
        unknown_argument_tools = sorted(set(self.tool_arguments).difference(KNOWN_TOOLS))
        if unknown_argument_tools:
            raise ValueError(f"tool_arguments contains unknown Tool(s): {', '.join(unknown_argument_tools)}")
        argument_tools_without_requirement = sorted(
            set(self.tool_arguments).difference(self.required_tools)
        )
        if argument_tools_without_requirement:
            raise ValueError(
                "tool_arguments must describe a required Tool: "
                + ", ".join(argument_tools_without_requirement)
            )
        for tool_name, arguments in self.tool_arguments.items():
            if not arguments:
                raise ValueError(f"tool_arguments.{tool_name} must not be empty")
            if any(not key.strip() for key in arguments):
                raise ValueError(f"tool_arguments.{tool_name} contains an empty argument name")
            unknown_arguments = sorted(set(arguments).difference(KNOWN_TOOL_ARGUMENTS[tool_name]))
            if unknown_arguments:
                raise ValueError(
                    f"tool_arguments.{tool_name} has unsupported argument(s): "
                    + ", ".join(unknown_arguments)
                )
        return self


class EvalCase(StrictModel):
    id: str
    category: str
    description: str = Field(min_length=1)
    fixture: str
    conversation_input: ConversationInput
    expectations: CaseExpectations
    tags: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def valid_case_id(cls, value: str) -> str:
        if not CASE_ID_PATTERN.fullmatch(value):
            raise ValueError("id must be a lowercase snake_case identifier")
        return value

    @field_validator("category")
    @classmethod
    def known_category(cls, value: str) -> str:
        if value not in CATEGORIES:
            raise ValueError(f"unknown category {value!r}")
        return value

    @field_validator("fixture")
    @classmethod
    def nonblank_fixture(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("fixture must be a non-blank fixture id")
        return value

    @field_validator("tags")
    @classmethod
    def unique_tags(cls, values: list[str]) -> list[str]:
        if any(not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", tag) for tag in values):
            raise ValueError("tags must be lowercase kebab-case identifiers")
        if len(values) != len(set(values)):
            raise ValueError("tags must not contain duplicates")
        return values


class SeedRequirements(StrictModel):
    users: list[str] = Field(default_factory=list)
    products: list[str] = Field(default_factory=list)
    orders: list[str] = Field(default_factory=list)
    order_items: list[str] = Field(default_factory=list)
    after_sales_cases: list[str] = Field(default_factory=list)

    @field_validator(*RESOURCE_KINDS)
    @classmethod
    def valid_resource_keys(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("resource requirements must not contain duplicates")
        if any(not RESOURCE_KEY_PATTERN.fullmatch(value) for value in values):
            raise ValueError("resource keys must be lowercase snake_case identifiers")
        return values


class KnowledgeRequirements(StrictModel):
    required_ids: list[str] = Field(default_factory=list)
    absent_ids: list[str] = Field(default_factory=list)
    product_scope_keys: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def ids_do_not_overlap(self) -> KnowledgeRequirements:
        overlap = set(self.required_ids).intersection(self.absent_ids)
        if overlap:
            raise ValueError(f"Knowledge ids cannot be both required and absent: {sorted(overlap)}")
        if len(set(self.product_scope_keys.values())) != len(self.product_scope_keys):
            raise ValueError("Product knowledge keys must be unique within a Fixture")
        if any(
            not RESOURCE_KEY_PATTERN.fullmatch(alias)
            or not RESOURCE_KEY_PATTERN.fullmatch(knowledge_key)
            for alias, knowledge_key in self.product_scope_keys.items()
        ):
            raise ValueError("product_scope_keys must map lowercase snake_case keys")
        return self


class ExistingAfterSalesCaseRecipe(StrictModel):
    type: Literal["REFUND", "EXCHANGE", "RETURN_REFUND", "WARRANTY_SERVICE"]
    status: Literal["PENDING", "PROCESSING", "COMPLETED", "REJECTED", "CANCELLED"]


class ProvisionRecipe(StrictModel):
    user: Literal["isolated"] = "isolated"
    product: str
    order_status: Literal["DELIVERED"] = "DELIVERED"
    delivered_days_ago: int = Field(ge=1)
    order_items: int = Field(default=1, ge=1)
    warranty_provider: Literal["BRAND", "STORE", "NONE"] | None = None
    warranty_months: int | None = Field(default=None, ge=0)
    store_key: str | None = None
    existing_after_sales_case: ExistingAfterSalesCaseRecipe | None = None

    @model_validator(mode="after")
    def store_warranty_has_verified_key(self) -> ProvisionRecipe:
        if self.warranty_provider == "STORE" and not (self.store_key and self.store_key.strip()):
            raise ValueError("STORE warranty provision requires a store_key")
        return self


class ConversationFixture(StrictModel):
    initial_status: Literal["AGENT_ACTIVE"] = "AGENT_ACTIVE"
    isolation: Literal["FRESH_PER_CASE"] = "FRESH_PER_CASE"


class CleanupBoundary(StrictModel):
    mode: Literal["READ_ONLY", "DISPOSABLE_PER_CASE"]
    delete_only_fixture_owned_rows: bool = True
    resources: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def cleanup_matches_mode(self) -> CleanupBoundary:
        if not self.resources:
            raise ValueError("fixtures must declare their case-owned cleanup resources")
        if len(self.resources) != len(set(self.resources)):
            raise ValueError("cleanup resources must not contain duplicates")
        unknown = sorted(set(self.resources).difference(CLEANUP_RESOURCES))
        if unknown:
            raise ValueError(f"unknown cleanup resource(s): {', '.join(unknown)}")
        return self


class EvalFixture(StrictModel):
    id: str
    description: str = Field(min_length=1)
    required_seed: SeedRequirements = Field(default_factory=SeedRequirements)
    knowledge: KnowledgeRequirements = Field(default_factory=KnowledgeRequirements)
    provision: ProvisionRecipe | None = None
    conversation: ConversationFixture = Field(default_factory=ConversationFixture)
    cleanup: CleanupBoundary

    @field_validator("id")
    @classmethod
    def valid_fixture_id(cls, value: str) -> str:
        if not CASE_ID_PATTERN.fullmatch(value):
            raise ValueError("fixture id must be a lowercase snake_case identifier")
        return value

    @model_validator(mode="after")
    def provision_uses_declared_product(self) -> EvalFixture:
        if self.provision and self.provision.product not in self.required_seed.products:
            raise ValueError("provision.product must also be listed in required_seed.products")
        if self.provision and self.cleanup.mode != "DISPOSABLE_PER_CASE":
            raise ValueError("fixtures with provision recipes must be disposable per case")
        undeclared_products = set(self.knowledge.product_scope_keys).difference(
            self.required_seed.products
        )
        if undeclared_products:
            raise ValueError(
                "Knowledge product_scope_keys must name required_seed.products: "
                f"{sorted(undeclared_products)}"
            )
        return self


@dataclass(frozen=True)
class EvalDataset:
    root: Path
    manifest: DatasetManifest
    cases: tuple[EvalCase, ...]
    fixtures: dict[str, EvalFixture]


@dataclass(frozen=True)
class FixtureInventory:
    """Seed and Knowledge keys confirmed available by a setup/preflight caller."""

    seed: dict[str, frozenset[str]]
    knowledge_ids: frozenset[str]


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DatasetValidationError(f"{path}: cannot read valid UTF-8 JSON: {exc}") from exc


def _parse(model_type: type[BaseModel], path: Path) -> Any:
    try:
        return model_type.model_validate(_load_json(path))
    except ValidationError as exc:
        raise DatasetValidationError(f"{path}: {exc}") from exc


def load_dataset(root: Path | str = DEFAULT_DATASET_ROOT) -> EvalDataset:
    """Load every case and fixture JSON; validate uniqueness and references."""
    root = Path(root)
    manifest = _parse(DatasetManifest, root / "dataset.json")
    fixture_paths = sorted((root / "fixtures").glob("*.json"))
    case_paths = sorted((root / "cases").glob("**/*.json"))
    if not fixture_paths:
        raise DatasetValidationError(f"{root / 'fixtures'}: no fixture JSON files found")
    if not case_paths:
        raise DatasetValidationError(f"{root / 'cases'}: no case JSON files found")

    fixtures: dict[str, EvalFixture] = {}
    for path in fixture_paths:
        fixture = _parse(EvalFixture, path)
        if fixture.id in fixtures:
            raise DatasetValidationError(f"duplicate fixture id {fixture.id!r}: {path}")
        fixtures[fixture.id] = fixture

    cases: list[EvalCase] = []
    seen_case_ids: dict[str, Path] = {}
    for path in case_paths:
        case = _parse(EvalCase, path)
        if path.parent.name != case.category:
            raise DatasetValidationError(f"{path}: category {case.category!r} does not match its directory")
        if case.id in seen_case_ids:
            raise DatasetValidationError(f"duplicate case id {case.id!r}: {seen_case_ids[case.id]} and {path}")
        seen_case_ids[case.id] = path
        if case.fixture not in fixtures:
            raise DatasetValidationError(f"{path}: fixture {case.fixture!r} is not defined in evals/fixtures")
        cases.append(case)

    return EvalDataset(root=root, manifest=manifest, cases=tuple(cases), fixtures=fixtures)


def validate_fixture_availability(fixture: EvalFixture, inventory: FixtureInventory) -> None:
    """Raise a precise error when a declared Seed or Knowledge resource is missing.

    A preflight caller builds the inventory through its existing Service boundary.
    This is a reusable check, not a DB adapter or an Eval Runner.
    """
    for kind in RESOURCE_KINDS:
        required = getattr(fixture.required_seed, kind)
        available = inventory.seed.get(kind, frozenset())
        missing = sorted(set(required).difference(available))
        if missing:
            raise MissingFixtureResourceError(
                f"fixture {fixture.id!r} requires missing Seed {kind}: {', '.join(missing)}"
            )
    missing_knowledge = sorted(set(fixture.knowledge.required_ids).difference(inventory.knowledge_ids))
    if missing_knowledge:
        raise MissingFixtureResourceError(
            f"fixture {fixture.id!r} requires missing Knowledge document(s): {', '.join(missing_knowledge)}"
        )
    unexpected_knowledge = sorted(set(fixture.knowledge.absent_ids).intersection(inventory.knowledge_ids))
    if unexpected_knowledge:
        raise DatasetValidationError(
            f"fixture {fixture.id!r} expects Knowledge document(s) to be absent: {', '.join(unexpected_knowledge)}"
        )
