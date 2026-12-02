"""Versioned schema migrations compatible with both SQLite and PostgreSQL."""

import logging
from datetime import datetime
from sqlalchemy import Column, String, DateTime, text, inspect
from database import Base, engine

logger = logging.getLogger("vyaparplus.migrations")


class SchemaMigration(Base):
    __tablename__ = "schema_migrations"
    version = Column(String, primary_key=True)
    applied_at = Column(DateTime, default=datetime.utcnow)


def _add_column_if_missing(conn, inspector, table: str, col_name: str, col_def: str) -> None:
    if not inspector.has_table(table):
        return
    existing = {c["name"] for c in inspector.get_columns(table)}
    if col_name not in existing:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))
        logger.info("Applied column migration: %s.%s", table, col_name)


def run_migrations() -> None:
    """Create missing tables and apply idempotent versioned schema upgrades."""
    Base.metadata.create_all(bind=engine)

    migrations = [
        (
            "001_owner_settings_and_pins",
            [
                ("owners", "gstin", "VARCHAR DEFAULT ''"),
                ("owners", "address", "VARCHAR DEFAULT ''"),
                ("owners", "cashier_pin", "VARCHAR DEFAULT '1234'"),
                ("owners", "owner_pin", "VARCHAR DEFAULT '0000'"),
            ],
        ),
        (
            "002_product_and_invoice_fields",
            [
                ("products", "cost_price", "FLOAT DEFAULT 0.0"),
                ("products", "hsn_code", "VARCHAR DEFAULT ''"),
                ("products", "barcode", "VARCHAR DEFAULT ''"),
                ("products", "batch_no", "VARCHAR DEFAULT ''"),
                ("products", "expiry_date", "VARCHAR DEFAULT ''"),
                ("invoices", "customer_id", "INTEGER"),
                ("invoices", "cost_total", "FLOAT DEFAULT 0.0"),
                ("invoices", "items_json", "TEXT DEFAULT '[]'"),
            ],
        ),
        (
            "003_otp_rate_limiting",
            [
                ("otp_verifications", "attempts", "INTEGER DEFAULT 0"),
                ("otp_verifications", "last_sent_at", "TIMESTAMP"),
            ],
        ),
    ]

    with engine.begin() as conn:
        applied = {
            row[0] for row in conn.execute(text("SELECT version FROM schema_migrations")).fetchall()
        }
        inspector = inspect(engine)
        for version, col_specs in migrations:
            if version in applied:
                continue
            for table, col_name, col_def in col_specs:
                _add_column_if_missing(conn, inspector, table, col_name, col_def)
            conn.execute(
                text("INSERT INTO schema_migrations (version, applied_at) VALUES (:v, :ts)"),
                {"v": version, "ts": datetime.utcnow()},
            )
            logger.info("Recorded migration %s", version)
