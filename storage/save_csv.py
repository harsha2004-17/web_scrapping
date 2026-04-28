import csv
from pathlib import Path
from typing import Any


def save_to_csv(records: list[dict[str, Any]], output_path: Path) -> Path:
    """Save records to a CSV file."""

    if not records:
        output_path.write_text("", encoding="utf-8")
        return output_path

    fieldnames = sorted({key for record in records for key in record.keys()})
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)
    return output_path
