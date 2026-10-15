"""Database administration confined to reserved evaluation schemas."""
from sqlalchemy import inspect, text
from sqlalchemy.schema import CreateSchema
from sqlalchemy.orm import sessionmaker

from app.models.knowledge_chunk_index import KnowledgeChunkIndex
from app.repositories.knowledge_index import KnowledgeIndexRepository

LAB_SCHEMAS = frozenset({"t50_5_corpus", "t50_5_regression"})


def isolated_index_repository(engine, schema: str) -> KnowledgeIndexRepository:
    if schema not in LAB_SCHEMAS:
        raise ValueError("Only reserved T50.5 schemas are allowed")
    if engine.dialect.name != "postgresql":
        raise ValueError("Real retrieval lab requires PostgreSQL")
    with engine.begin() as connection:
        if not connection.scalar(text("SELECT extversion FROM pg_extension WHERE extname='vector'")):
            raise ValueError("pgvector must already be installed; lab never migrates public")
        connection.execute(CreateSchema(schema, if_not_exists=True))
        # Every ORM statement is qualified, including DELETE/INSERT.
        isolated = connection.execution_options(schema_translate_map={None: schema})
        KnowledgeChunkIndex.__table__.create(isolated, checkfirst=True)
    scoped_engine = engine.execution_options(schema_translate_map={None: schema})
    return KnowledgeIndexRepository(sessionmaker(bind=scoped_engine, expire_on_commit=False))


def public_snapshot(engine) -> dict:
    """Read-only hash/count of public data; never serialize business records."""
    snapshot = {}
    with engine.connect() as connection:
        quote = connection.dialect.identifier_preparer.quote
        for table in sorted(inspect(connection).get_table_names(schema="public")):
            qualified = f"public.{quote(table)}"
            row = connection.execute(text(
                "SELECT count(*), md5(COALESCE(string_agg(body, E'\\n' ORDER BY body), '')) "
                f"FROM (SELECT row_to_json(t)::text AS body FROM {qualified} t) rows"
            )).one()
            snapshot[table] = {"rows": row[0], "md5": row[1]}
    return snapshot


def database_metadata(engine, schema):
    if schema not in LAB_SCHEMAS:
        raise ValueError("Only reserved T50.5 schemas are allowed")
    with engine.connect() as connection:
        return {
            "postgresql": connection.scalar(text("SELECT version()")),
            "pgvector": connection.scalar(text("SELECT extversion FROM pg_extension WHERE extname='vector'")),
            "schema": schema,
            "indexes": list(connection.scalars(text(
                "SELECT indexname FROM pg_indexes WHERE schemaname=:schema ORDER BY indexname"
            ), {"schema": schema})),
            "embedding_type": connection.scalar(text(
                "SELECT format_type(a.atttypid,a.atttypmod) FROM pg_attribute a "
                "JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname=:schema AND c.relname='knowledge_chunk_indexes' "
                "AND a.attname='embedding' AND NOT a.attisdropped"
            ), {"schema": schema}),
        }
