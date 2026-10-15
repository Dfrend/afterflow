import hashlib
import re

from sqlalchemy import Connection, inspect, text


def _column_names(connection: Connection, table_name: str) -> set[str]:
    return {column["name"] for column in inspect(connection).get_columns(table_name)}


def _backfill_product_knowledge_keys(connection: Connection) -> None:
    rows = connection.execute(
        text("SELECT id, knowledge_key, name, brand, model, category FROM products ORDER BY id")
    ).mappings().all()
    used = {
        row["knowledge_key"].strip()
        for row in rows
        if row["knowledge_key"] and row["knowledge_key"].strip()
    }
    for row in rows:
        if row["knowledge_key"] and row["knowledge_key"].strip():
            continue
        identity = " ".join(
            str(row[field] or "") for field in ("brand", "model", "name", "category")
        ).strip()
        slug = re.sub(r"[^a-z0-9]+", "_", identity.casefold()).strip("_")
        if not slug:
            digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
            slug = f"item_{digest}"
        base = f"product_{slug}"[:128]
        candidate = base
        suffix = 2
        while candidate in used:
            suffix_text = f"_{suffix}"
            candidate = f"{base[:128 - len(suffix_text)]}{suffix_text}"
            suffix += 1
        connection.execute(
            text('UPDATE products SET knowledge_key = :key WHERE id = :id'),
            {"key": candidate, "id": row["id"]},
        )
        used.add(candidate)


def _check_constraint_names(connection: Connection, table_name: str) -> set[str]:
    return {
        constraint["name"]
        for constraint in inspect(connection).get_check_constraints(table_name)
        if constraint["name"]
    }


def _drop_columns(
    connection: Connection,
    table_name: str,
    column_names: set[str],
) -> None:
    existing = _column_names(connection, table_name)
    for column_name in sorted(existing.intersection(column_names)):
        connection.execute(
            text(f'ALTER TABLE "{table_name}" DROP COLUMN "{column_name}"')
        )


def _replace_check_constraint(
    connection: Connection,
    table_name: str,
    constraint_name: str,
    expression: str,
) -> None:
    if constraint_name in _check_constraint_names(connection, table_name):
        connection.execute(
            text(
                f'ALTER TABLE "{table_name}" '
                f'DROP CONSTRAINT "{constraint_name}"'
            )
        )
    connection.execute(
        text(
            f'ALTER TABLE "{table_name}" '
            f'ADD CONSTRAINT "{constraint_name}" CHECK ({expression})'
        )
    )


def _drop_check_constraint(
    connection: Connection,
    table_name: str,
    constraint_name: str,
) -> None:
    if constraint_name in _check_constraint_names(connection, table_name):
        connection.execute(
            text(
                f'ALTER TABLE "{table_name}" '
                f'DROP CONSTRAINT "{constraint_name}"'
            )
        )



def ensure_knowledge_index_dimension(
    connection: Connection, dimensions: int
) -> bool:
    """Drop stale rebuildable vectors when the configured dimension changes.

    Returns True when the derived index table was removed. Markdown remains the
    source of truth, so rebuilding the index is the supported data migration.
    """
    if dimensions <= 0:
        raise ValueError("embedding dimensions must be positive")
    if connection.dialect.name != "postgresql":
        return False
    if not inspect(connection).has_table("knowledge_chunk_indexes"):
        return False
    current_type = connection.scalar(text(
        "SELECT format_type(attribute.atttypid, attribute.atttypmod) "
        "FROM pg_attribute AS attribute "
        "JOIN pg_class AS relation ON relation.oid = attribute.attrelid "
        "JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace "
        "WHERE namespace.nspname = current_schema() "
        "AND relation.relname = 'knowledge_chunk_indexes' "
        "AND attribute.attname = 'embedding' AND NOT attribute.attisdropped"
    ))
    expected_type = f"vector({dimensions})"
    if isinstance(current_type, str) and current_type.casefold() == expected_type:
        return False
    connection.execute(text('DROP TABLE "knowledge_chunk_indexes"'))
    return True


def ensure_pgvector_extension(connection: Connection) -> None:
    """Install the PostgreSQL extension required by the Knowledge vector column."""
    if connection.dialect.name != "postgresql":
        return
    try:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    except Exception as exc:
        raise RuntimeError(
            "Knowledge indexing requires the PostgreSQL pgvector extension; "
            "install the vector extension and grant CREATE EXTENSION permission"
        ) from exc


def ensure_knowledge_index_support(connection: Connection) -> None:
    """Idempotently create the PostgreSQL lexical and approximate-vector indexes."""
    if connection.dialect.name != "postgresql":
        return
    try:
        connection.execute(text(
            'CREATE INDEX IF NOT EXISTS "ix_kci_lexical_gin" '
            'ON "knowledge_chunk_indexes" USING gin '
            "(to_tsvector('simple', lexical_text))"
        ))
        connection.execute(text(
            'CREATE INDEX IF NOT EXISTS "ix_kci_embedding_hnsw" '
            'ON "knowledge_chunk_indexes" USING hnsw '
            '(embedding vector_cosine_ops)'
        ))
        connection.execute(text(
            'CREATE INDEX IF NOT EXISTS "ix_kci_knowledge_scope" '
            'ON "knowledge_chunk_indexes" (knowledge_type, scope, scope_key)'
        ))
    except Exception as exc:
        raise RuntimeError(
            "Could not create PostgreSQL Knowledge FTS/vector indexes; "
            "verify pgvector is installed and supports HNSW"
        ) from exc

def upgrade_legacy_schema(connection: Connection) -> None:
    """Bring the T2 schema forward without requiring Alembic."""
    # These nullable additions are compatible with existing development
    # databases on both supported local SQLite and PostgreSQL setups.
    inspector = inspect(connection)
    if inspector.has_table("knowledge_chunk_indexes"):
        knowledge_columns = _column_names(connection, "knowledge_chunk_indexes")
        if "title" not in knowledge_columns:
            connection.execute(text(
                'ALTER TABLE "knowledge_chunk_indexes" '
                "ADD COLUMN \"title\" TEXT NOT NULL DEFAULT ''"
            ))
    if inspector.has_table("handoff_tickets") and inspector.has_table("support_agents"):
        handoff_columns = _column_names(connection, "handoff_tickets")
        if "support_agent_id" not in handoff_columns:
            connection.execute(
                text(
                    'ALTER TABLE "handoff_tickets" '
                    'ADD COLUMN "support_agent_id" INTEGER '
                    'REFERENCES "support_agents" (id) ON DELETE RESTRICT'
                )
            )
        if "resolution_summary" not in handoff_columns:
            connection.execute(
                text('ALTER TABLE "handoff_tickets" ADD COLUMN "resolution_summary" TEXT')
            )
        indexes = {
            index["name"] for index in inspect(connection).get_indexes("handoff_tickets")
        }
        if "ix_handoff_tickets_support_agent_id" not in indexes:
            connection.execute(
                text(
                    'CREATE INDEX "ix_handoff_tickets_support_agent_id" '
                    'ON "handoff_tickets" ("support_agent_id")'
                )
            )

    if inspector.has_table("agent_runs"):
        run_columns = _column_names(connection, "agent_runs")
        for column_name in (
            "provider_attempt_count", "tool_validation_count", "tool_execution_count",
            "tool_retry_count", "guard_trigger_count",
        ):
            if column_name not in run_columns:
                connection.execute(text(
                    f'ALTER TABLE "agent_runs" ADD COLUMN "{column_name}" '
                    'INTEGER NOT NULL DEFAULT 0'
                ))
        if "final_error_type" not in run_columns:
            connection.execute(text(
                'ALTER TABLE "agent_runs" ADD COLUMN "final_error_type" VARCHAR(50)'
            ))

    if inspector.has_table("agent_steps"):
        agent_step_columns = _column_names(connection, "agent_steps")
        if "evaluation_facts" not in agent_step_columns:
            connection.execute(text(
                'ALTER TABLE "agent_steps" ADD COLUMN "evaluation_facts" JSON'
            ))

    if inspector.has_table("tool_observations"):
        tool_observation_columns = _column_names(connection, "tool_observations")
        if "confirmation_request_id" not in tool_observation_columns:
            connection.execute(text(
                'ALTER TABLE "tool_observations" ADD COLUMN "confirmation_request_id" INTEGER '
                'REFERENCES "confirmation_requests" (id) ON DELETE RESTRICT'
            ))
        if "evaluation_facts" not in tool_observation_columns:
            connection.execute(text(
                'ALTER TABLE "tool_observations" ADD COLUMN "evaluation_facts" JSON'
            ))

    if inspector.has_table("confirmation_requests"):
        confirmation_columns = _column_names(connection, "confirmation_requests")
        if "source_agent_run_id" not in confirmation_columns:
            connection.execute(text(
                'ALTER TABLE "confirmation_requests" ADD COLUMN "source_agent_run_id" INTEGER '
                'REFERENCES "agent_runs" (id) ON DELETE RESTRICT'
            ))
        if "source_agent_step_no" not in confirmation_columns:
            connection.execute(text(
                'ALTER TABLE "confirmation_requests" ADD COLUMN "source_agent_step_no" INTEGER'
            ))
        indexes = {
            index["name"] for index in inspect(connection).get_indexes("confirmation_requests")
        }
        if "ix_confirmation_requests_source_agent_run_id" not in indexes:
            connection.execute(text(
                'CREATE INDEX "ix_confirmation_requests_source_agent_run_id" '
                'ON "confirmation_requests" ("source_agent_run_id")'
            ))

    if inspector.has_table("handoff_tickets"):
        handoff_columns = _column_names(connection, "handoff_tickets")
        if "origin" not in handoff_columns:
            connection.execute(text(
                'ALTER TABLE "handoff_tickets" ADD COLUMN "origin" VARCHAR(32) '
                'NOT NULL DEFAULT \'OTHER\''
            ))
        if "source_agent_run_id" not in handoff_columns:
            connection.execute(text(
                'ALTER TABLE "handoff_tickets" ADD COLUMN "source_agent_run_id" INTEGER '
                'REFERENCES "agent_runs" (id) ON DELETE RESTRICT'
            ))
        if "source_agent_step_no" not in handoff_columns:
            connection.execute(text(
                'ALTER TABLE "handoff_tickets" ADD COLUMN "source_agent_step_no" INTEGER'
            ))
        if "source_confirmation_id" not in handoff_columns:
            connection.execute(text(
                'ALTER TABLE "handoff_tickets" ADD COLUMN "source_confirmation_id" INTEGER '
                'REFERENCES "confirmation_requests" (id) ON DELETE RESTRICT'
            ))
        if "system_message_id" not in handoff_columns:
            connection.execute(text(
                'ALTER TABLE "handoff_tickets" ADD COLUMN "system_message_id" INTEGER '
                'REFERENCES "messages" (id) ON DELETE RESTRICT'
            ))
        indexes = {index["name"] for index in inspect(connection).get_indexes("handoff_tickets")}
        for name, column in (
            ("ix_handoff_tickets_source_agent_run_id", "source_agent_run_id"),
            ("ix_handoff_tickets_source_confirmation_id", "source_confirmation_id"),
        ):
            if name not in indexes:
                connection.execute(text(
                    f'CREATE INDEX "{name}" ON "handoff_tickets" ("{column}")'
                ))

    if connection.dialect.name != "postgresql":
        return

    columns = _column_names(connection, "orders")
    if "paid_at" not in columns:
        connection.execute(
            text('ALTER TABLE "orders" ADD COLUMN "paid_at" TIMESTAMP WITH TIME ZONE')
        )
    if "shipped_at" not in columns:
        connection.execute(
            text(
                'ALTER TABLE "orders" '
                'ADD COLUMN "shipped_at" TIMESTAMP WITH TIME ZONE'
            )
        )

    product_columns = _column_names(connection, "products")
    if "brand" not in product_columns:
        connection.execute(
            text('ALTER TABLE "products" ADD COLUMN "brand" VARCHAR(100)')
        )
    if "model" not in product_columns:
        connection.execute(
            text('ALTER TABLE "products" ADD COLUMN "model" VARCHAR(100)')
        )
    if "knowledge_key" not in product_columns:
        connection.execute(
            text('ALTER TABLE "products" ADD COLUMN "knowledge_key" VARCHAR(128)')
        )
    _backfill_product_knowledge_keys(connection)
    product_indexes = {
        index["name"] for index in inspect(connection).get_indexes("products")
    }
    if "ix_products_knowledge_key" not in product_indexes:
        connection.execute(
            text(
                'CREATE UNIQUE INDEX "ix_products_knowledge_key" '
                'ON "products" ("knowledge_key")'
            )
        )
    if connection.dialect.name == "postgresql":
        connection.execute(
            text('ALTER TABLE "products" ALTER COLUMN "knowledge_key" SET NOT NULL')
        )
    _replace_check_constraint(
        connection,
        "products",
        "ck_products_knowledge_key_non_blank",
        "length(trim(knowledge_key)) > 0",
    )

    order_item_columns = _column_names(connection, "order_items")
    if "store_key" not in order_item_columns:
        connection.execute(
            text('ALTER TABLE "order_items" ADD COLUMN "store_key" VARCHAR(128)')
        )
    if "warranty_provider" not in order_item_columns:
        connection.execute(
            text('ALTER TABLE "order_items" ADD COLUMN "warranty_provider" VARCHAR(10)')
        )
    if "warranty_months" not in order_item_columns:
        connection.execute(
            text('ALTER TABLE "order_items" ADD COLUMN "warranty_months" INTEGER')
        )
    if "warranty_months" in _column_names(connection, "products"):
        connection.execute(
            text(
                "UPDATE order_items SET warranty_months = ("
                "SELECT products.warranty_months FROM products "
                "WHERE products.id = order_items.product_id) "
                "WHERE warranty_months IS NULL AND EXISTS ("
                "SELECT 1 FROM products WHERE products.id = order_items.product_id "
                "AND products.warranty_months IS NOT NULL)"
            )
        )
        connection.execute(
            text(
                "UPDATE order_items SET warranty_provider = "
                "CASE WHEN warranty_months = 0 THEN 'NONE' ELSE NULL END "
                "WHERE warranty_provider IS NULL AND warranty_months IS NOT NULL"
            )
        )

    # These columns were introduced by the previous model but are not present
    # in the latest DATA_MODEL.md.
    _drop_columns(connection, "users", {"created_at", "updated_at"})
    _drop_columns(connection, "products", {"created_at", "updated_at"})
    _drop_columns(connection, "orders", {"updated_at"})
    _drop_columns(connection, "order_items", {"created_at", "updated_at"})

    # Remove the previous constraint before normalizing old enum spellings or
    # mapping the deprecated RETURN value into the current RETURN_REFUND type.
    _drop_check_constraint(connection, "after_sales_cases", "after_sales_type")
    case_columns = _column_names(connection, "after_sales_cases")
    if "warranty_resolution" not in case_columns:
        connection.execute(
            text('ALTER TABLE "after_sales_cases" ADD COLUMN "warranty_resolution" VARCHAR(11)')
        )
    # Preserve decisions attached to historical warranty types before merging them.
    connection.execute(
        text(
            "UPDATE after_sales_cases SET warranty_resolution = CASE LOWER(type) "
            "WHEN 'warranty_repair' THEN 'REPAIR' "
            "WHEN 'warranty_replacement' THEN 'REPLACEMENT' "
            "ELSE warranty_resolution END "
            "WHERE LOWER(type) IN ('warranty_repair', 'warranty_replacement')"
        )
    )

    # Normalize values from the T2 lowercase representation before applying
    # the new uppercase enum constraints.
    connection.execute(
        text(
            "UPDATE orders SET status = CASE LOWER(status) "
            "WHEN 'pending' THEN 'PENDING_PAYMENT' "
            "WHEN 'pending_payment' THEN 'PENDING_PAYMENT' "
            "WHEN 'paid' THEN 'PAID' "
            "WHEN 'shipped' THEN 'SHIPPED' "
            "WHEN 'delivered' THEN 'DELIVERED' "
            "WHEN 'completed' THEN 'COMPLETED' "
            "WHEN 'cancelled' THEN 'CANCELLED' "
            "ELSE UPPER(status) END"
        )
    )
    connection.execute(
        text(
            "UPDATE after_sales_cases SET type = CASE LOWER(type) "
            "WHEN 'refund' THEN 'REFUND' "
            "WHEN 'exchange' THEN 'EXCHANGE' "
            "WHEN 'return' THEN 'RETURN_REFUND' "
            "WHEN 'return_and_refund' THEN 'RETURN_REFUND' "
            "WHEN 'return_refund' THEN 'RETURN_REFUND' "
            "WHEN 'warranty_repair' THEN 'WARRANTY_SERVICE' "
            "WHEN 'warranty_replacement' THEN 'WARRANTY_SERVICE' "
            "ELSE UPPER(type) END, "
            "status = UPPER(status)"
        )
    )

    _replace_check_constraint(
        connection,
        "orders",
        "order_status",
        "status IN ('PENDING_PAYMENT', 'PAID', 'SHIPPED', 'DELIVERED', "
        "'COMPLETED', 'CANCELLED')",
    )
    _replace_check_constraint(
        connection,
        "after_sales_cases",
        "after_sales_type",
        "type IN ('REFUND', 'EXCHANGE', 'RETURN_REFUND', 'WARRANTY_SERVICE')",
    )
    _replace_check_constraint(
        connection,
        "after_sales_cases",
        "warranty_resolution",
        "warranty_resolution IS NULL OR warranty_resolution IN ('REPAIR', 'REPLACEMENT')",
    )
    _replace_check_constraint(
        connection,
        "order_items",
        "ck_order_items_warranty_months_non_negative",
        "warranty_months IS NULL OR warranty_months >= 0",
    )
    _replace_check_constraint(
        connection,
        "order_items",
        "ck_order_items_warranty_provider",
        "warranty_provider IS NULL OR warranty_provider IN ('BRAND', 'STORE', 'NONE')",
    )
    _replace_check_constraint(
        connection,
        "order_items",
        "ck_order_items_store_key_non_blank",
        "store_key IS NULL OR length(trim(store_key)) > 0",
    )
    _replace_check_constraint(
        connection,
        "order_items",
        "ck_order_items_store_warranty_requires_store_key",
        "(warranty_provider = 'STORE' AND store_key IS NOT NULL) OR "
        "(warranty_provider IS NULL OR warranty_provider <> 'STORE')",
    )
    _drop_check_constraint(
        connection, "products", "ck_products_warranty_months_non_negative"
    )
    _drop_columns(connection, "products", {"warranty_months"})
    connection.execute(
        text(
            'ALTER TABLE "after_sales_cases" '
            'ALTER COLUMN "type" TYPE VARCHAR(32)'
        )
    )
    _replace_check_constraint(
        connection,
        "after_sales_cases",
        "after_sales_status",
        "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'REJECTED', 'CANCELLED')",
    )

    index_name = "uq_after_sales_cases_order_item_effective"
    existing_indexes = {
        index["name"]
        for index in inspect(connection).get_indexes("after_sales_cases")
    }
    if index_name not in existing_indexes:
        duplicate = connection.execute(
            text(
                "SELECT order_item_id FROM after_sales_cases "
                "WHERE status IN ('PENDING', 'PROCESSING', 'COMPLETED') "
                "GROUP BY order_item_id HAVING COUNT(*) > 1 LIMIT 1"
            )
        ).first()
        if duplicate is not None:
            raise RuntimeError(
                "Cannot add the effective after-sales unique index: "
                f"order_item_id={duplicate[0]} has multiple effective cases. "
                "Resolve the duplicate records, then rerun database initialization."
            )
        connection.execute(
            text(
                'CREATE UNIQUE INDEX "uq_after_sales_cases_order_item_effective" '
                'ON "after_sales_cases" ("order_item_id") '
                "WHERE status IN ('PENDING', 'PROCESSING', 'COMPLETED')"
            )
        )
