import json
from pathlib import Path
from typing import Any


def save_to_json(records: list[dict[str, Any]], output_path: Path) -> Path:
    """Save records to a JSON file."""

    output_path.write_text(
        json.dumps(records, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return output_path
