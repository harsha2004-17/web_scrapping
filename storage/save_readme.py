from __future__ import annotations

from pathlib import Path
from typing import Any

from scraper.parser import PageAnalysis, StructuredPageContent


def save_to_readme(
    records: list[dict[str, Any]],
    analyses: list[PageAnalysis],
    page_contents: list[StructuredPageContent],
    requested_fields: dict[str, bool],
    extra_fields: dict[str, str],
    strategy_used: str,
    output_path: Path,
    record_preview_limit: int = 25,
) -> Path:
    """Save the scrape result as a structured Markdown report."""

    selected_fields = [
        field_name for field_name, enabled in requested_fields.items() if enabled
    ] + list(extra_fields.keys())

    first_analysis = analyses[0] if analyses else None
    pagination_detected = any(analysis.next_page_url for analysis in analyses)
    pages_scraped = len(page_contents)

    lines: list[str] = [
        "# Scraped Website Report",
        "",
        "## Scrape Summary",
        "",
        f"- Fetch strategy used: `{strategy_used}`",
        f"- Pages scraped: `{pages_scraped}`",
        f"- Records extracted: `{len(records)}`",
        f"- Pagination detected: `{'yes' if pagination_detected else 'no'}`",
        f"- Detected page type: `{first_analysis.strategy if first_analysis else 'unknown'}`",
        f"- Detected container selector: `{first_analysis.container_selector if first_analysis and first_analysis.container_selector else 'not detected'}`",
        "",
        "## Requested Fields",
        "",
    ]

    if selected_fields:
        lines.extend([f"- `{field_name}`" for field_name in selected_fields])
    else:
        lines.append("- No fields were requested.")

    if first_analysis and first_analysis.field_selectors:
        lines.extend(
            [
                "",
                "## Detected Selectors",
                "",
            ]
        )
        for field_name, selector in first_analysis.field_selectors.items():
            lines.append(f"- `{field_name}`: `{selector}`")

    if first_analysis and first_analysis.reasons:
        lines.extend(
            [
                "",
                "## Detection Notes",
                "",
            ]
        )
        for reason in first_analysis.reasons:
            lines.append(f"- {reason}")

    lines.extend(
        [
            "",
            "## Page Content",
            "",
        ]
    )

    if not page_contents:
        lines.append("No page-level content was extracted.")
    else:
        for index, page in enumerate(page_contents, start=1):
            lines.extend(
                [
                    f"### Page {index}",
                    "",
                    f"- URL: {page.url}",
                    f"- Title: {page.title or 'not detected'}",
                    f"- Meta description: {page.meta_description or 'not detected'}",
                    "",
                ]
            )

            if page.headings:
                lines.append("#### Headings")
                lines.append("")
                for heading in page.headings:
                    lines.append(f"- `{heading['level']}` {heading['text']}")
                lines.append("")

            if page.paragraphs:
                lines.append("#### Paragraphs")
                lines.append("")
                for paragraph in page.paragraphs:
                    lines.append(f"- {paragraph}")
                lines.append("")

            if page.lists:
                lines.append("#### Lists")
                lines.append("")
                for list_index, items in enumerate(page.lists, start=1):
                    lines.append(f"- List {list_index}: {' | '.join(items)}")
                lines.append("")

            if page.tables:
                lines.append("#### Tables")
                lines.append("")
                for table_index, table in enumerate(page.tables, start=1):
                    lines.append(f"- Table {table_index}")
                    headers = table.get("headers") or []
                    rows = table.get("rows") or []
                    if headers:
                        lines.append("")
                        lines.extend(build_markdown_table(headers, rows))
                    else:
                        for row in rows:
                            lines.append(f"  - {' | '.join(row)}")
                    lines.append("")

            if page.markdown_content:
                lines.append("#### Markdown Content")
                lines.append("")
                lines.append("```markdown")
                lines.append(page.markdown_content)
                lines.append("```")
                lines.append("")

    lines.extend(
        [
            "## Structured Records",
            "",
        ]
    )

    if not records:
        lines.append("No records were extracted.")
    else:
        preview_records = records[:record_preview_limit]
        columns = sorted({key for record in preview_records for key in record.keys()})
        rows = [[stringify_cell(record.get(column)) for column in columns] for record in preview_records]
        lines.extend(build_markdown_table(columns, rows))
        if len(records) > record_preview_limit:
            lines.extend(
                [
                    "",
                    f"_Showing the first {record_preview_limit} of {len(records)} records._",
                ]
            )

    output_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return output_path


def build_markdown_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    """Build a Markdown table from headers and row values."""

    safe_headers = [stringify_cell(value) for value in headers]
    lines = [
        f"| {' | '.join(safe_headers)} |",
        f"| {' | '.join('---' for _ in safe_headers)} |",
    ]

    for row in rows:
        safe_row = [stringify_cell(value) for value in row]
        safe_row += [""] * (len(safe_headers) - len(safe_row))
        lines.append(f"| {' | '.join(safe_row[: len(safe_headers)])} |")

    return lines


def stringify_cell(value: Any) -> str:
    """Convert table values into Markdown-safe strings."""

    if value is None:
        return ""
    return str(value).replace("\n", " ").replace("|", "\\|").strip()
