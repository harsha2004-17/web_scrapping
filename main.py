from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from config import ScraperSettings
from scraper.fetcher import RequestsFetcher, SeleniumFetcher
from scraper.parser import PageAnalysis, StructuredPageContent, extract_structured_page_content, parse_page
from scraper.utils import (
    configure_logging,
    deduplicate_records,
    parse_mapping_input,
    parse_yes_no,
    safe_filename,
)
from storage.database import save_records_to_db
from storage.save_csv import save_to_csv
from storage.save_json import save_to_json
from storage.save_readme import save_to_readme


LOGGER = logging.getLogger(__name__)


def prompt_user_inputs(settings: ScraperSettings) -> tuple[
    str,
    dict[str, bool],
    dict[str, str],
    dict[str, str],
]:
    """Collect scraping preferences from the CLI."""

    print("Production Web Scraper")
    print("-" * 24)

    url = input("Website URL: ").strip()
    if not url:
        raise ValueError("A URL is required.")
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"

    requested_fields = {
        "title": parse_yes_no(input("Extract titles? [yes/no]: ")),
        "price": parse_yes_no(input("Extract prices? [yes/no]: ")),
        "link": parse_yes_no(input("Extract links? [yes/no]: ")),
        "image": parse_yes_no(input("Extract images? [yes/no]: ")),
    }

    extra_fields = parse_mapping_input(
        input(
            "Any other fields? Use field=css_selector or field=css_selector::attr(name), "
            "comma-separated. Leave blank to skip: "
        )
    )
    selector_overrides = parse_mapping_input(
        input(
            "Optional selector overrides? Example container=.card,title=h2 a,price=.amount. "
            "Leave blank for auto-detection: "
        )
    )

    max_pages_raw = input(f"Max pages to scrape [{settings.max_pages}]: ").strip()
    if max_pages_raw:
        settings.max_pages = max(1, int(max_pages_raw))

    if not any(requested_fields.values()) and not extra_fields:
        raise ValueError("Choose at least one core field or provide extra fields.")

    return url, requested_fields, extra_fields, selector_overrides


def scrape_site(
    url: str,
    requested_fields: dict[str, bool],
    extra_fields: dict[str, str],
    selector_overrides: dict[str, str],
    settings: ScraperSettings,
    preferred_method: str = "requests",
) -> tuple[list[dict[str, Any]], list[PageAnalysis], list[StructuredPageContent], str]:
    """Scrape one or more pages and return records plus analysis metadata."""

    requests_fetcher = RequestsFetcher(settings)
    selenium_fetcher = SeleniumFetcher(settings)

    all_records: list[dict[str, Any]] = []
    analyses: list[PageAnalysis] = []
    page_contents: list[StructuredPageContent] = []
    seen_page_urls: set[str] = set()
    next_page_url: str | None = url

    for page_number in range(1, settings.max_pages + 1):
        if not next_page_url or next_page_url in seen_page_urls:
            break

        seen_page_urls.add(next_page_url)
        fetcher = selenium_fetcher if preferred_method == "selenium" else requests_fetcher
        fetch_result = fetcher.fetch(next_page_url)

        records, analysis = parse_page(
            html=fetch_result.html,
            base_url=fetch_result.url,
            requested_fields=requested_fields,
            extra_field_selectors=extra_fields,
            selector_overrides=selector_overrides,
        )

        if analysis.should_try_selenium and preferred_method != "selenium":
            LOGGER.info("Switching to Selenium because the page appears to be dynamic.")
            try:
                fetch_result = selenium_fetcher.fetch(next_page_url)
                preferred_method = "selenium"
                records, analysis = parse_page(
                    html=fetch_result.html,
                    base_url=fetch_result.url,
                    requested_fields=requested_fields,
                    extra_field_selectors=extra_fields,
                    selector_overrides=selector_overrides,
                )
            except Exception as exc:
                LOGGER.warning("Selenium fallback failed: %s", exc)

        page_contents.append(
            extract_structured_page_content(
                html=fetch_result.html,
                base_url=fetch_result.url,
            )
        )
        analyses.append(analysis)

        timestamp = datetime.utcnow().isoformat(timespec="seconds") + "Z"
        for record in records:
            record["source_url"] = fetch_result.url
            record["page_number"] = page_number
            record["scraped_at"] = timestamp
        all_records.extend(records)

        LOGGER.info(
            "Page %s scraped with %s: %s records detected",
            page_number,
            fetch_result.method,
            len(records),
        )

        next_page_url = analysis.next_page_url
        if not next_page_url:
            break

    return deduplicate_records(all_records), analyses, page_contents, preferred_method


def build_output_paths(base_url: str, settings: ScraperSettings) -> tuple[Path, Path, Path]:
    """Build output paths for CSV, JSON, and Markdown exports."""

    domain = urlparse(base_url).netloc or "scraped_site"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename_root = f"{safe_filename(domain)}_{timestamp}"
    return (
        settings.data_dir / f"{filename_root}.csv",
        settings.data_dir / f"{filename_root}.json",
        settings.data_dir / f"{filename_root}_README.md",
    )


def print_analysis(analyses: list[PageAnalysis], strategy_used: str) -> None:
    """Print a readable summary of how the site was analyzed."""

    if not analyses:
        return

    first_analysis = analyses[0]
    print("\nAnalysis Summary")
    print("-" * 24)
    print(f"Fetch strategy used: {strategy_used}")
    print(f"Detected page type: {first_analysis.strategy}")
    print(f"Detected container selector: {first_analysis.container_selector or 'not detected'}")

    if first_analysis.field_selectors:
        print("Detected field selectors:")
        for field_name, selector in first_analysis.field_selectors.items():
            print(f"  - {field_name}: {selector}")

    if first_analysis.reasons:
        print("Detection notes:")
        for reason in first_analysis.reasons:
            print(f"  - {reason}")

    if any(analysis.next_page_url for analysis in analyses):
        print("Pagination detected: yes")
    else:
        print("Pagination detected: no")


def print_sample_output(records: list[dict[str, Any]]) -> None:
    """Display a small preview of the scraped records."""

    print("\nSample Output")
    print("-" * 24)
    if not records:
        print("No records were extracted.")
        return

    sample = records[:2]
    for index, record in enumerate(sample, start=1):
        print(f"{index}. {record}")


def print_data_management_examples(settings: ScraperSettings) -> None:
    """Show example snippets for downstream data analysis and DB management."""

    print("\nData Management Examples")
    print("-" * 24)
    print("Load data into pandas:")
    print(
        "from storage.database import load_dataframe\n"
        f"df = load_dataframe(r'{settings.database_path}', '{settings.table_name}')\n"
        "print(df.head())"
    )
    print("\nFilter or search records:")
    print(
        "from storage.database import fetch_records\n"
        f"cheap_items = fetch_records(r'{settings.database_path}', '{settings.table_name}', "
        "filters={'price': '$19.99'})\n"
        f"matching_titles = fetch_records(r'{settings.database_path}', '{settings.table_name}', "
        "search='shoe', limit=10)"
    )
    print("\nUpdate or delete records:")
    print(
        "from storage.database import update_record, delete_record\n"
        f"update_record(r'{settings.database_path}', '{settings.table_name}', 1, "
        "{'price': '$24.99'})\n"
        f"delete_record(r'{settings.database_path}', '{settings.table_name}', 2)"
    )


def main() -> None:
    """CLI entry point for scraping and storing structured data."""

    settings = ScraperSettings()
    configure_logging(settings.log_level)

    try:
        url, requested_fields, extra_fields, selector_overrides = prompt_user_inputs(
            settings
        )
        records, analyses, page_contents, strategy_used = scrape_site(
            url=url,
            requested_fields=requested_fields,
            extra_fields=extra_fields,
            selector_overrides=selector_overrides,
            settings=settings,
        )

        csv_path, json_path, readme_path = build_output_paths(url, settings)
        save_to_csv(records, csv_path)
        save_to_json(records, json_path)
        save_to_readme(
            records=records,
            analyses=analyses,
            page_contents=page_contents,
            requested_fields=requested_fields,
            extra_fields=extra_fields,
            strategy_used=strategy_used,
            output_path=readme_path,
        )
        inserted = save_records_to_db(records, settings.database_path, settings.table_name)

        print_analysis(analyses, strategy_used)
        print_sample_output(records)

        print("\nSaved Files")
        print("-" * 24)
        print(f"CSV: {csv_path}")
        print(f"JSON: {json_path}")
        print(f"README: {readme_path}")
        print(f"SQLite: {settings.database_path} ({inserted} rows inserted)")

        print_data_management_examples(settings)
    except KeyboardInterrupt:
        print("\nScraping cancelled by user.")
    except Exception as exc:
        LOGGER.exception("Application failed")
        print(f"\nError: {exc}")


if __name__ == "__main__":
    main()
