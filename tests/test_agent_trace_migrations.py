import unittest

from sqlalchemy import create_engine, inspect, text

from app.db.migrations import upgrade_legacy_schema


class AgentTraceMigrationTests(unittest.TestCase):
    def test_existing_trace_tables_gain_t35_correlation_fields_idempotently(self):
        engine = create_engine("sqlite+pysqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE agent_runs (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE agent_steps (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE messages (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE support_agents (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE confirmation_requests (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE tool_observations (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE handoff_tickets (id INTEGER PRIMARY KEY)"))
                upgrade_legacy_schema(connection)
                upgrade_legacy_schema(connection)

                confirmation_columns = {
                    column["name"] for column in inspect(connection).get_columns("confirmation_requests")
                }
                agent_step_columns = {
                    column["name"] for column in inspect(connection).get_columns("agent_steps")
                }
                tool_columns = {
                    column["name"] for column in inspect(connection).get_columns("tool_observations")
                }
                handoff_columns = {
                    column["name"] for column in inspect(connection).get_columns("handoff_tickets")
                }
                self.assertTrue({
                    "source_agent_run_id", "source_agent_step_no",
                }.issubset(confirmation_columns))
                self.assertIn("evaluation_facts", agent_step_columns)
                self.assertTrue({"confirmation_request_id", "evaluation_facts"}.issubset(tool_columns))
                self.assertTrue({
                    "origin", "source_agent_run_id", "source_agent_step_no",
                    "source_confirmation_id", "system_message_id",
                }.issubset(handoff_columns))
                connection.execute(text("INSERT INTO agent_steps (id, evaluation_facts) VALUES (1, '{\"retrieved_evidence_ids\": []}')"))
                self.assertEqual(connection.execute(text(
                    "SELECT evaluation_facts FROM agent_steps WHERE id = 1"
                )).scalar_one(), '{"retrieved_evidence_ids": []}')
                connection.execute(text("INSERT INTO handoff_tickets (id) VALUES (1)"))
                self.assertEqual(connection.execute(text(
                    "SELECT origin FROM handoff_tickets WHERE id = 1"
                )).scalar_one(), "OTHER")
        finally:
            engine.dispose()

    def test_existing_agent_run_table_gains_t34_counters_idempotently(self):
        engine = create_engine("sqlite+pysqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(text(
                    "CREATE TABLE agent_runs (id INTEGER PRIMARY KEY, final_error_code VARCHAR(100))"
                ))
                upgrade_legacy_schema(connection)
                upgrade_legacy_schema(connection)
                columns = {column["name"] for column in inspect(connection).get_columns("agent_runs")}
                self.assertTrue({
                    "provider_attempt_count", "tool_validation_count", "tool_execution_count",
                    "tool_retry_count", "guard_trigger_count", "final_error_type",
                }.issubset(columns))
                connection.execute(text("INSERT INTO agent_runs (id) VALUES (1)"))
                counts = connection.execute(text(
                    "SELECT provider_attempt_count, tool_validation_count, tool_execution_count, "
                    "tool_retry_count, guard_trigger_count FROM agent_runs WHERE id = 1"
                )).one()
                self.assertEqual(counts, (0, 0, 0, 0, 0))
        finally:
            engine.dispose()
