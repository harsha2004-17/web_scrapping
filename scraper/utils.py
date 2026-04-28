import json
import logging
import random
import re
import time
from pathlib import Path
from typing import Any


def configure_logging(level: str = "INFO") -> None:
    """Configure application-wide logging."""

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


def polite_delay(delay_seconds: float, jitter_seconds: float = 0.0) -> None:
    """Add a small delay between requests to avoid hammering the site."""

    sleep_for = max(delay_seconds + random.uniform(0, jitter_seconds), 0)
    time.sleep(sleep_for)


def normalize_whitespace(value: str | None) -> str:
    """Collapse repeated whitespace into a single space."""

    return re.sub(r"\s+", " ", value or "").strip()


def safe_filename(value: str) -> str:
    """Convert arbitrary text into a filesystem-safe name."""

    sanitized = re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_")
    return sanitized or "output"


def ensure_directory(path: Path) -> Path:
    """Create a directory if it does not already exist."""

    path.mkdir(parents=True, exist_ok=True)
    return path


def parse_yes_no(value: str) -> bool:
    """Convert common yes/no strings into booleans."""

    return value.strip().lower() in {"y", "yes", "true", "1"}


def parse_mapping_input(raw_value: str) -> dict[str, str]:
    """
    Parse user input in the format `key=value,key=value`.

    Values may also include `::attr(attribute_name)` for attribute extraction.
    """

    mapping: dict[str, str] = {}
    if not raw_value.strip():
        return mapping

    for chunk in raw_value.split(","):
        piece = chunk.strip()
        if not piece:
            continue
        if "=" not in piece:
            raise ValueError(
                f"Invalid input '{piece}'. Use the format field=css_selector."
            )
        key, value = piece.split("=", 1)
        mapping[key.strip()] = value.strip()
    return mapping


def deduplicate_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove duplicate records while preserving original order."""

    seen: set[str] = set()
    unique_records: list[dict[str, Any]] = []

    for record in records:
        preferred_identity = {
            "title": record.get("title"),
            "price": record.get("price"),
            "link": record.get("link"),
            "image": record.get("image"),
        }
        material_identity = {
            key: value
            for key, value in record.items()
            if key not in {"scraped_at", "source_url", "page_number"}
        }
        identity_source = (
            preferred_identity
            if any(preferred_identity.values())
            else material_identity
        )
        identity = json.dumps(identity_source, sort_keys=True, default=str)
        if identity in seen:
            continue
        seen.add(identity)
        unique_records.append(record)

    return unique_records
