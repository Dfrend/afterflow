from sqlalchemy import Connection, inspect, text


def _column_names(connection: Connection, table_name: str) -> set[str]:
    return {column["name"] for column in inspect(connection).get_columns(table_name)}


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


def upgrade_legacy_schema(connection: Connection) -> None:
    """Bring the T2 schema forward without requiring Alembic."""
    # These nullable additions are compatible with existing development
    # databases on both supported local SQLite and PostgreSQL setups.
    inspector = inspect(connection)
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
    if "warranty_months" not in product_columns:
        connection.execute(
            text('ALTER TABLE "products" ADD COLUMN "warranty_months" INTEGER')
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
        "products",
        "ck_products_warranty_months_non_negative",
        "warranty_months IS NULL OR warranty_months >= 0",
    )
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
