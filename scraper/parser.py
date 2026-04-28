from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from bs4.element import Tag

from scraper.utils import normalize_whitespace


LOGGER = logging.getLogger(__name__)

PRICE_PATTERN = re.compile(
    r"(?:[\$\u20ac\u00a3\u20b9]\s?\d[\d,]*(?:\.\d{1,2})?)|"
    r"(?:\d[\d,]*(?:\.\d{1,2})?\s?(?:USD|EUR|GBP|INR))",
    re.IGNORECASE,
)
NEXT_TEXT_PATTERN = re.compile(
    r"^(next|next page|older|more|>|>>|\u00bb|\u203a)$",
    re.IGNORECASE,
)


@dataclass(slots=True)
class PageAnalysis:
    """Metadata about the page structure discovered during parsing."""

    strategy: str
    container_selector: str | None
    field_selectors: dict[str, str] = field(default_factory=dict)
    items_found: int = 0
    next_page_url: str | None = None
    should_try_selenium: bool = False
    reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class StructuredPageContent:
    """Structured page-level content for Markdown and README exports."""

    url: str
    title: str | None
    meta_description: str | None
    markdown_content: str | None = None
    headings: list[dict[str, str]] = field(default_factory=list)
    paragraphs: list[str] = field(default_factory=list)
    lists: list[list[str]] = field(default_factory=list)
    tables: list[dict[str, list[Any]]] = field(default_factory=list)


def parse_page(
    html: str,
    base_url: str,
    requested_fields: dict[str, bool],
    extra_field_selectors: dict[str, str] | None = None,
    selector_overrides: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], PageAnalysis]:
    """Parse a page and return structured records plus page analysis."""

    extra_field_selectors = extra_field_selectors or {}
    selector_overrides = selector_overrides or {}
    soup = BeautifulSoup(html, "lxml")
    dynamic_reasons = detect_dynamic_markers(soup)

    containers, container_selector = discover_containers(
        soup=soup,
        requested_fields=requested_fields,
        extra_field_selectors=extra_field_selectors,
        selector_overrides=selector_overrides,
    )

    next_page_url = detect_next_page_url(soup, base_url)

    if not containers:
        analysis = PageAnalysis(
            strategy="dynamic" if dynamic_reasons else "static",
            container_selector=container_selector,
            items_found=0,
            next_page_url=next_page_url,
            should_try_selenium=bool(dynamic_reasons),
            reasons=dynamic_reasons or ["No repeated content containers were detected."],
        )
        return [], analysis

    items: list[dict[str, Any]] = []
    for container in containers:
        record = extract_record(
            container=container,
            base_url=base_url,
            requested_fields=requested_fields,
            extra_field_selectors=extra_field_selectors,
            selector_overrides=selector_overrides,
        )
        if any(value not in {None, ""} for value in record.values()):
            items.append(record)

    field_selectors = infer_field_selectors(
        container=containers[0],
        requested_fields=requested_fields,
        extra_field_selectors=extra_field_selectors,
        selector_overrides=selector_overrides,
    )

    analysis = PageAnalysis(
        strategy="dynamic" if dynamic_reasons and not items else "static",
        container_selector=container_selector,
        field_selectors=field_selectors,
        items_found=len(items),
        next_page_url=next_page_url,
        should_try_selenium=bool(dynamic_reasons) and not items,
        reasons=dynamic_reasons,
    )
    return items, analysis


def extract_structured_page_content(html: str, base_url: str) -> StructuredPageContent:
    """Extract structured page content suitable for a readable Markdown report."""

    soup = BeautifulSoup(html, "lxml")
    main_container = soup.select_one("main, article, [role='main']") or soup.body or soup

    title = normalize_whitespace(
        (soup.title.get_text(" ", strip=True) if soup.title else None)
        or extract_meta_value(soup, "meta[property='og:title']")
        or extract_meta_value(soup, "meta[name='twitter:title']")
    )
    meta_description = normalize_whitespace(
        extract_meta_value(soup, "meta[name='description']")
        or extract_meta_value(soup, "meta[property='og:description']")
        or extract_meta_value(soup, "meta[name='twitter:description']")
    )

    return StructuredPageContent(
        url=base_url,
        title=title or None,
        meta_description=meta_description or None,
        markdown_content=extract_markdown_content(html),
        headings=extract_headings(main_container),
        paragraphs=extract_paragraphs(main_container),
        lists=extract_lists(main_container),
        tables=extract_tables(main_container),
    )


def extract_markdown_content(html: str) -> str | None:
    """Convert the main page content to Markdown using BeautifulSoup only."""

    soup = BeautifulSoup(html, "lxml")
    main_container = soup.select_one("main, article, [role='main']") or soup.body or soup
    markdown_lines: list[str] = []

    for element in main_container.find_all(
        ["h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "table"],
        recursive=True,
    ):
        if not isinstance(element, Tag):
            continue

        if re.fullmatch(r"h[1-6]", element.name or ""):
            text = normalize_whitespace(element.get_text(" ", strip=True))
            if text:
                level = int(element.name[1])
                markdown_lines.append(f"{'#' * level} {text}")
                markdown_lines.append("")
            continue

        if element.name == "p":
            text = normalize_whitespace(element.get_text(" ", strip=True))
            if text and len(text) >= 20:
                markdown_lines.append(text)
                markdown_lines.append("")
            continue

        if element.name in {"ul", "ol"}:
            list_items = [
                normalize_whitespace(item.get_text(" ", strip=True))
                for item in element.find_all("li", recursive=False)
            ]
            list_items = [item for item in list_items if item]
            if list_items:
                for index, item in enumerate(list_items, start=1):
                    prefix = f"{index}." if element.name == "ol" else "-"
                    markdown_lines.append(f"{prefix} {item}")
                markdown_lines.append("")
            continue

        if element.name == "table":
            table_lines = convert_table_to_markdown(element)
            if table_lines:
                markdown_lines.extend(table_lines)
                markdown_lines.append("")

    cleaned = "\n".join(markdown_lines).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned or None


def convert_table_to_markdown(table: Tag) -> list[str]:
    """Convert a HTML table to a Markdown table."""

    headers = [
        normalize_whitespace(cell.get_text(" ", strip=True))
        for cell in table.select("thead th")
    ]
    rows: list[list[str]] = []

    for row in table.select("tr"):
        cells = [
            normalize_whitespace(cell.get_text(" ", strip=True))
            for cell in row.find_all(["td", "th"])
        ]
        cells = [cell for cell in cells if cell]
        if not cells:
            continue
        if headers and cells == headers:
            continue
        rows.append(cells)

    if not rows and not headers:
        return []

    if not headers and rows:
        column_count = max(len(row) for row in rows)
        headers = [f"Column {index}" for index in range(1, column_count + 1)]

    lines = [
        f"| {' | '.join(cell.replace('|', '\\|') for cell in headers)} |",
        f"| {' | '.join('---' for _ in headers)} |",
    ]

    for row in rows:
        padded_row = row + [""] * (len(headers) - len(row))
        lines.append(
            f"| {' | '.join(cell.replace('|', '\\|') for cell in padded_row[:len(headers)])} |"
        )

    return lines


def discover_containers(
    soup: BeautifulSoup,
    requested_fields: dict[str, bool],
    extra_field_selectors: dict[str, str],
    selector_overrides: dict[str, str],
) -> tuple[list[Tag], str | None]:
    """Identify repeated item containers that likely represent record cards."""

    override_selector = selector_overrides.get("container")
    if override_selector:
        overridden = [tag for tag in soup.select(override_selector) if isinstance(tag, Tag)]
        if overridden:
            return overridden, override_selector

    candidates: list[tuple[float, str, list[Tag]]] = []

    for parent in soup.find_all(True):
        child_groups: dict[str, list[Tag]] = defaultdict(list)
        for child in parent.find_all(["article", "div", "li", "section"], recursive=False):
            signature = build_container_signature(child)
            if signature:
                child_groups[signature].append(child)

        for signature, group in child_groups.items():
            if 2 <= len(group) <= 100:
                score = score_group(group, requested_fields, extra_field_selectors)
                if score > 0:
                    candidates.append((score, signature, group))

    if not candidates:
        return [], None

    best_score, best_selector, best_group = max(candidates, key=lambda item: item[0])
    LOGGER.info(
        "Detected container selector %s with score %.2f and %s items",
        best_selector,
        best_score,
        len(best_group),
    )
    return best_group, best_selector


def extract_meta_value(soup: BeautifulSoup, selector: str) -> str | None:
    """Extract the content attribute of a meta tag."""

    element = soup.select_one(selector)
    if not element:
        return None
    return element.get("content")


def extract_headings(container: Tag) -> list[dict[str, str]]:
    """Extract ordered headings from the main content area."""

    headings: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for heading in container.find_all(re.compile(r"^h[1-6]$"))[:30]:
        text = normalize_whitespace(heading.get_text(" ", strip=True))
        if not text:
            continue
        key = (heading.name, text)
        if key in seen:
            continue
        seen.add(key)
        headings.append({"level": heading.name.upper(), "text": text})

    return headings


def extract_paragraphs(container: Tag) -> list[str]:
    """Extract meaningful paragraphs from the main content area."""

    paragraphs: list[str] = []
    seen: set[str] = set()

    for paragraph in container.find_all("p")[:80]:
        text = normalize_whitespace(paragraph.get_text(" ", strip=True))
        if len(text) < 40 or text in seen:
            continue
        seen.add(text)
        paragraphs.append(text)
        if len(paragraphs) >= 12:
            break

    return paragraphs


def extract_lists(container: Tag) -> list[list[str]]:
    """Extract list content from the main content area."""

    list_blocks: list[list[str]] = []

    for list_tag in container.find_all(["ul", "ol"])[:10]:
        items = [
            normalize_whitespace(item.get_text(" ", strip=True))
            for item in list_tag.find_all("li", recursive=False)
        ]
        items = [item for item in items if item]
        if not items:
            continue
        list_blocks.append(items[:10])

    return list_blocks


def extract_tables(container: Tag) -> list[dict[str, list[Any]]]:
    """Extract a compact representation of tables from the page."""

    tables: list[dict[str, list[Any]]] = []

    for table in container.find_all("table")[:5]:
        headers = [
            normalize_whitespace(cell.get_text(" ", strip=True))
            for cell in table.select("thead th")
        ]

        rows: list[list[str]] = []
        for row in table.select("tr"):
            cells = [
                normalize_whitespace(cell.get_text(" ", strip=True))
                for cell in row.find_all(["td", "th"])
            ]
            cells = [cell for cell in cells if cell]
            if not cells:
                continue
            if headers and cells == headers:
                continue
            rows.append(cells[:10])
            if len(rows) >= 10:
                break

        if rows:
            tables.append({"headers": headers, "rows": rows})

    return tables


def build_container_signature(element: Tag) -> str | None:
    """Create a short CSS-like signature for a repeated container."""

    classes = [value for value in element.get("class", []) if is_selector_friendly(value)]
    if classes:
        return f"{element.name}.{'.'.join(classes[:2])}"

    data_testid = element.get("data-testid")
    if data_testid:
        return f'{element.name}[data-testid="{data_testid}"]'

    if element.name in {"article", "li"}:
        return element.name

    return None


def score_group(
    group: list[Tag],
    requested_fields: dict[str, bool],
    extra_field_selectors: dict[str, str],
) -> float:
    """Score a repeated group of elements to find the most likely item card."""

    sample = group[: min(len(group), 12)]
    total_score = 0.0

    for container in sample:
        container_text = normalize_whitespace(container.get_text(" ", strip=True))
        if 20 <= len(container_text) <= 600:
            total_score += 1.0

        title_element = find_title_element(container)
        price_match = find_price(container)
        link_element = find_link_element(container, title_element=title_element)
        image_element = find_image_element(container)

        if requested_fields.get("title") and title_element:
            total_score += 2.5
        if requested_fields.get("price") and price_match[1]:
            total_score += 2.5
        if requested_fields.get("link") and link_element:
            total_score += 1.5
        if requested_fields.get("image") and image_element:
            total_score += 1.0

        for selector in extra_field_selectors.values():
            css_selector, _ = split_selector_and_attr(selector)
            if css_selector and container.select_one(css_selector):
                total_score += 1.0

    total_score += min(len(group), 25) / 4
    return total_score


def detect_dynamic_markers(soup: BeautifulSoup) -> list[str]:
    """Look for signs that a page depends heavily on JavaScript rendering."""

    reasons: list[str] = []

    if soup.find(id="__next"):
        reasons.append("Found Next.js root container (#__next).")
    if soup.find(id="__nuxt"):
        reasons.append("Found Nuxt root container (#__nuxt).")
    if soup.find(attrs={"data-reactroot": True}):
        reasons.append("Found React root marker (data-reactroot).")

    script_payload = " ".join(
        script.get_text(" ", strip=True)[:400] for script in soup.find_all("script")[:20]
    )
    for marker, message in {
        "__NEXT_DATA__": "Found Next.js data bootstrap script.",
        "webpackChunk": "Found webpack chunk loader markers.",
        "__NUXT__": "Found Nuxt state bootstrap script.",
        "apollo-state": "Found client-side Apollo state bootstrap.",
    }.items():
        if marker in script_payload:
            reasons.append(message)

    visible_text = normalize_whitespace(soup.get_text(" ", strip=True))
    if len(visible_text) < 200 and len(soup.find_all("script")) > 10:
        reasons.append("Page has very little server-rendered text and many script tags.")

    return reasons


def detect_next_page_url(soup: BeautifulSoup, base_url: str) -> str | None:
    """Detect a likely pagination link for the next page."""

    rel_next = soup.select_one('a[rel="next"], link[rel="next"]')
    if rel_next and rel_next.get("href"):
        return urljoin(base_url, rel_next["href"])

    for link in soup.select("a[href]"):
        label = " ".join(
            filter(
                None,
                [
                    link.get("aria-label"),
                    link.get("title"),
                    normalize_whitespace(link.get_text(" ", strip=True)),
                ],
            )
        )
        if NEXT_TEXT_PATTERN.match(label.strip()):
            return urljoin(base_url, link["href"])

    current = soup.select_one(
        '[aria-current="page"], .active, .current, .selected, li.active, li.current'
    )
    if current:
        next_anchor = current.find_next("a", href=True)
        if next_anchor:
            return urljoin(base_url, next_anchor["href"])

    return None


def extract_record(
    container: Tag,
    base_url: str,
    requested_fields: dict[str, bool],
    extra_field_selectors: dict[str, str],
    selector_overrides: dict[str, str],
) -> dict[str, Any]:
    """Extract a structured record from a single item container."""

    record: dict[str, Any] = {}

    title_element = select_overridden_element(container, selector_overrides.get("title"))
    if not title_element:
        title_element = find_title_element(container)

    _, price_value = resolve_price_element(
        container,
        selector_expression=selector_overrides.get("price"),
    )
    link_element = select_overridden_element(container, selector_overrides.get("link"))
    if not link_element:
        link_element = find_link_element(container, title_element=title_element)
    image_element = select_overridden_element(container, selector_overrides.get("image"))
    if not image_element:
        image_element = find_image_element(container)

    if requested_fields.get("title"):
        record["title"] = extract_text_value(title_element)
    if requested_fields.get("price"):
        record["price"] = price_value
    if requested_fields.get("link"):
        record["link"] = extract_link_value(link_element, base_url)
    if requested_fields.get("image"):
        record["image"] = extract_media_value(image_element, base_url)

    for field_name, selector_expression in extra_field_selectors.items():
        element = select_overridden_element(container, selector_expression)
        record[field_name] = extract_generic_value(
            element=element,
            selector_expression=selector_expression,
            base_url=base_url,
        )

    return record


def infer_field_selectors(
    container: Tag,
    requested_fields: dict[str, bool],
    extra_field_selectors: dict[str, str],
    selector_overrides: dict[str, str],
) -> dict[str, str]:
    """Return human-readable field selectors used for extraction."""

    selectors: dict[str, str] = {}

    if requested_fields.get("title"):
        title_override = selector_overrides.get("title")
        title_element = select_overridden_element(container, title_override) or find_title_element(
            container
        )
        selectors["title"] = title_override or build_relative_selector(title_element, container)

    if requested_fields.get("price"):
        price_override = selector_overrides.get("price")
        price_element, _ = resolve_price_element(container, price_override)
        selectors["price"] = price_override or build_relative_selector(price_element, container)

    if requested_fields.get("link"):
        link_override = selector_overrides.get("link")
        title_element = select_overridden_element(
            container,
            selector_overrides.get("title"),
        ) or find_title_element(container)
        link_element = select_overridden_element(container, link_override) or find_link_element(
            container,
            title_element=title_element,
        )
        selectors["link"] = link_override or build_relative_selector(link_element, container)

    if requested_fields.get("image"):
        image_override = selector_overrides.get("image")
        image_element = select_overridden_element(
            container,
            image_override,
        ) or find_image_element(container)
        selectors["image"] = image_override or build_relative_selector(image_element, container)

    for field_name, selector_expression in extra_field_selectors.items():
        selectors[field_name] = selector_expression

    return selectors


def resolve_price_element(
    container: Tag,
    selector_expression: str | None = None,
) -> tuple[Tag | None, str | None]:
    """Resolve the price value either through override selectors or heuristics."""

    if selector_expression:
        element = select_overridden_element(container, selector_expression)
        value = extract_generic_value(element, selector_expression, base_url=None)
        return element, value
    return find_price(container)


def find_title_element(container: Tag) -> Tag | None:
    """Find a likely title element inside a content card."""

    for selector in [
        '[itemprop="name"]',
        "h1",
        "h2",
        "h3",
        "h4",
        "a[title]",
        "a[href]",
        "strong",
    ]:
        for candidate in container.select(selector):
            text = extract_text_value(candidate)
            if text and 2 <= len(text) <= 140:
                return candidate
    return None


def find_price(container: Tag) -> tuple[Tag | None, str | None]:
    """Find a likely price element and value inside a content card."""

    for candidate in container.find_all(True):
        text = normalize_whitespace(candidate.get_text(" ", strip=True))
        match = PRICE_PATTERN.search(text)
        if match:
            return candidate, match.group(0)

    full_text = normalize_whitespace(container.get_text(" ", strip=True))
    match = PRICE_PATTERN.search(full_text)
    if match:
        return None, match.group(0)

    return None, None


def find_link_element(container: Tag, title_element: Tag | None = None) -> Tag | None:
    """Find a likely primary detail link inside a content card."""

    if title_element:
        if title_element.name == "a" and title_element.get("href"):
            return title_element
        wrapped_link = title_element.find_parent("a", href=True)
        if wrapped_link:
            return wrapped_link

    for candidate in container.select("a[href]"):
        href = candidate.get("href", "")
        if href and not href.startswith(("#", "javascript:")):
            return candidate
    return None


def find_image_element(container: Tag) -> Tag | None:
    """Find a likely image element inside a content card."""

    for selector in ["img[src]", "img[data-src]", "img[data-original]", "source[srcset]"]:
        candidate = container.select_one(selector)
        if candidate:
            return candidate
    return None


def select_overridden_element(container: Tag, selector_expression: str | None) -> Tag | None:
    """Select an element using a user-provided CSS selector expression."""

    if not selector_expression:
        return None
    css_selector, _ = split_selector_and_attr(selector_expression)
    if not css_selector:
        return None
    selected = container.select_one(css_selector)
    return selected if isinstance(selected, Tag) else None


def split_selector_and_attr(selector_expression: str | None) -> tuple[str | None, str | None]:
    """Split a selector of the form `.selector::attr(name)`."""

    if not selector_expression:
        return None, None
    if "::attr(" in selector_expression and selector_expression.endswith(")"):
        selector, attr_part = selector_expression.rsplit("::attr(", 1)
        return selector.strip(), attr_part[:-1].strip()
    return selector_expression.strip(), None


def extract_generic_value(
    element: Tag | None,
    selector_expression: str | None,
    base_url: str | None,
) -> str | None:
    """Extract text or an attribute value from a selected element."""

    if not element:
        return None

    _, attr_name = split_selector_and_attr(selector_expression)

    if attr_name:
        raw_value = element.get(attr_name)
    else:
        raw_value = normalize_whitespace(element.get_text(" ", strip=True))

    if not raw_value:
        return None

    if base_url and attr_name in {"href", "src"}:
        return urljoin(base_url, raw_value)
    return normalize_whitespace(raw_value)


def extract_text_value(element: Tag | None) -> str | None:
    """Extract normalized text from an element."""

    if not element:
        return None
    value = normalize_whitespace(element.get_text(" ", strip=True))
    return value or None


def extract_link_value(element: Tag | None, base_url: str) -> str | None:
    """Extract and normalize a link from an anchor element."""

    if not element:
        return None
    href = element.get("href")
    if not href:
        return None
    return urljoin(base_url, href)


def extract_media_value(element: Tag | None, base_url: str) -> str | None:
    """Extract and normalize an image or media URL."""

    if not element:
        return None

    value = (
        element.get("src")
        or element.get("data-src")
        or element.get("data-original")
        or extract_first_srcset_url(element.get("srcset"))
    )
    if not value:
        return None
    return urljoin(base_url, value)


def extract_first_srcset_url(srcset: str | None) -> str | None:
    """Return the first URL found in a srcset attribute."""

    if not srcset:
        return None
    first_entry = srcset.split(",")[0].strip()
    return first_entry.split(" ")[0] if first_entry else None


def build_relative_selector(element: Tag | None, root: Tag) -> str:
    """Build a short relative selector to describe how a field was found."""

    if not element:
        return "not_detected"

    parts: list[str] = []
    current: Tag | None = element

    while current and current is not root and len(parts) < 3:
        parts.append(build_selector_fragment(current))
        parent = current.parent
        current = parent if isinstance(parent, Tag) else None

    if not parts:
        return build_selector_fragment(element)
    return " ".join(reversed(parts))


def build_selector_fragment(element: Tag) -> str:
    """Build a concise CSS fragment for a single element."""

    if element.get("id") and is_selector_friendly(element["id"]):
        return f"#{element['id']}"

    if element.get("itemprop"):
        return f'{element.name}[itemprop="{element["itemprop"]}"]'

    classes = [value for value in element.get("class", []) if is_selector_friendly(value)]
    if classes:
        return f"{element.name}.{'.'.join(classes[:2])}"

    siblings: list[Tag] = []
    if isinstance(element.parent, Tag):
        siblings = element.parent.find_all(element.name, recursive=False)
    if len(siblings) > 1:
        position = siblings.index(element) + 1
        return f"{element.name}:nth-of-type({position})"

    return element.name


def is_selector_friendly(value: str) -> bool:
    """Check whether a class or id can be safely used in a CSS selector."""

    return bool(re.fullmatch(r"[A-Za-z0-9_-]+", value))
