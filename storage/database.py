from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd


def initialize_database(db_path: Path, table_name: str) -> None:
    """Create the SQLite database file if it does not exist."""

    with sqlite3.connect(db_path) as connection:
        connection.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {table_name} (
                id INTEGER PRIMARY KEY AUTOINCREMENT
            )
            """
        )


def save_records_to_db(
    records: list[dict[str, Any]],
    db_path: Path,
    table_name: str,
) -> int:
    """Insert records into SQLite, adding columns on demand."""

    initialize_database(db_path, table_name)
    if not records:
        return 0
    columns = normalize_columns(records)

    with sqlite3.connect(db_path) as connection:
        ensure_columns(connection, table_name, columns)

        ordered_columns = sorted(columns.keys())
        placeholders = ", ".join("?" for _ in ordered_columns)
        sql = (
            f"INSERT INTO {table_name} ({', '.join(ordered_columns)}) "
            f"VALUES ({placeholders})"
        )

        values = []
        for record in records:
            normalized = normalize_record(record)
            values.append([normalized.get(column) for column in ordered_columns])

        connection.executemany(sql, values)
        connection.commit()

    return len(records)


def fetch_records(
    db_path: Path,
    table_name: str,
    filters: dict[str, Any] | None = None,
    search: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch records from SQLite with optional exact filters and text search."""

    filters = filters or {}

    with sqlite3.connect(db_path) as connection:
        connection.row_factory = sqlite3.Row
        existing_columns = get_table_columns(connection, table_name)

        where_clauses: list[str] = []
        parameters: list[Any] = []

        for key, value in filters.items():
            normalized_key = normalize_column_name(key)
            if normalized_key not in existing_columns:
                continue
            where_clauses.append(f"{normalized_key} = ?")
            parameters.append(value)

        if search:
            searchable_columns = [column for column in existing_columns if column != "id"]
            if searchable_columns:
                search_clauses = [f"{column} LIKE ?" for column in searchable_columns]
                where_clauses.append(f"({' OR '.join(search_clauses)})")
                parameters.extend([f"%{search}%"] * len(searchable_columns))

        sql = f"SELECT * FROM {table_name}"
        if where_clauses:
            sql += f" WHERE {' AND '.join(where_clauses)}"
        sql += " ORDER BY id DESC"
        if limit:
            sql += f" LIMIT {int(limit)}"

        rows = connection.execute(sql, parameters).fetchall()
        return [dict(row) for row in rows]


def update_record(
    db_path: Path,
    table_name: str,
    record_id: int,
    updates: dict[str, Any],
) -> None:
    """Update a record in SQLite by its primary key."""

    if not updates:
        return

    normalized_updates = normalize_record(updates)
    with sqlite3.connect(db_path) as connection:
        ensure_columns(connection, table_name, normalized_updates)
        assignments = ", ".join(f"{column} = ?" for column in normalized_updates)
        parameters = list(normalized_updates.values()) + [record_id]
        connection.execute(
            f"UPDATE {table_name} SET {assignments} WHERE id = ?",
            parameters,
        )
        connection.commit()


def delete_record(db_path: Path, table_name: str, record_id: int) -> None:
    """Delete a record from SQLite by its primary key."""

    with sqlite3.connect(db_path) as connection:
        connection.execute(f"DELETE FROM {table_name} WHERE id = ?", (record_id,))
        connection.commit()


def load_dataframe(
    db_path: Path,
    table_name: str,
    query: str | None = None,
) -> pd.DataFrame:
    """Load scraped records into a pandas DataFrame."""

    sql = query or f"SELECT * FROM {table_name} ORDER BY id DESC"
    with sqlite3.connect(db_path) as connection:
        return pd.read_sql_query(sql, connection)


def normalize_columns(records: list[dict[str, Any]]) -> dict[str, str]:
    """Create a normalized key map from a list of records."""

    columns: dict[str, str] = {}
    for record in records:
        columns.update(normalize_record(record))
    return columns


def normalize_record(record: dict[str, Any]) -> dict[str, Any]:
    """Normalize record keys so they are safe SQLite column names."""

    normalized: dict[str, Any] = {}
    for key, value in record.items():
        normalized[normalize_column_name(key)] = value
    return normalized


def normalize_column_name(column_name: str) -> str:
    """Convert arbitrary field names into safe SQLite column names."""

    normalized = "".join(
        character.lower() if character.isalnum() else "_"
        for character in column_name.strip()
    )
    normalized = "_".join(filter(None, normalized.split("_")))
    if not normalized:
        return "column"
    if normalized[0].isdigit():
        normalized = f"field_{normalized}"
    return normalized


def ensure_columns(
    connection: sqlite3.Connection,
    table_name: str,
    columns: dict[str, Any],
) -> None:
    """Add any missing columns to the target table."""

    existing_columns = get_table_columns(connection, table_name)
    for column_name in columns.keys():
        if column_name in existing_columns:
            continue
        connection.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} TEXT")
    connection.commit()


def get_table_columns(connection: sqlite3.Connection, table_name: str) -> set[str]:
    """Return the set of column names for a SQLite table."""

    rows = connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {row[1] for row in rows}
