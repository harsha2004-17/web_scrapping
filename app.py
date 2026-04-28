import pandas as pd
import streamlit as st

from config import ScraperSettings
from main import build_output_paths, scrape_site
from scraper.utils import parse_mapping_input
from storage.database import save_records_to_db
from storage.save_csv import save_to_csv
from storage.save_json import save_to_json
from storage.save_readme import save_to_readme


st.set_page_config(page_title="Web Scraper UI", layout="wide")

st.title("Web Scraper UI")
st.markdown(
    "Extract full page content and structured records, then download the result as Markdown."
)

settings = ScraperSettings()

with st.sidebar:
    st.header("Scraping Settings")
    url = st.text_input("Website URL", placeholder="https://example.com")

    st.subheader("Requested Fields")
    column_left, column_right = st.columns(2)
    with column_left:
        req_title = st.checkbox("Title", value=True)
        req_price = st.checkbox("Price", value=True)
    with column_right:
        req_link = st.checkbox("Link", value=True)
        req_image = st.checkbox("Image", value=True)

    st.subheader("Advanced Configuration")
    extra_fields_str = st.text_input(
        "Extra Fields",
        placeholder="category=.cat, rating=.stars",
        help="Use field=css_selector, comma-separated.",
    )
    selector_overrides_str = st.text_input(
        "Selector Overrides",
        placeholder="container=.card, title=h2 a",
        help="Optional selector overrides. Leave blank for auto-detection.",
    )

    max_pages = st.number_input(
        "Max Pages",
        min_value=1,
        max_value=50,
        value=settings.max_pages,
    )

    start_btn = st.button("Start Scraping", type="primary", use_container_width=True)


if start_btn:
    if not url:
        st.error("Please enter a Website URL.")
    elif not url.startswith(("http://", "https://")):
        url = f"https://{url}"

    requested_fields = {
        "title": req_title,
        "price": req_price,
        "link": req_link,
        "image": req_image,
    }
    extra_fields = parse_mapping_input(extra_fields_str) if extra_fields_str else {}
    selector_overrides = (
        parse_mapping_input(selector_overrides_str) if selector_overrides_str else {}
    )
    settings.max_pages = int(max_pages)

    if url and (any(requested_fields.values()) or extra_fields):
        with st.spinner(f"Scraping {url} and building a Markdown report..."):
            try:
                records, analyses, page_contents, strategy_used = scrape_site(
                    url=url,
                    requested_fields=requested_fields,
                    extra_fields=extra_fields,
                    selector_overrides=selector_overrides,
                    settings=settings,
                    preferred_method="selenium",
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
                inserted = save_records_to_db(
                    records,
                    settings.database_path,
                    settings.table_name,
                )

                if records or page_contents:
                    st.success(
                        f"Scrape completed using {strategy_used}. "
                        f"Extracted {len(records)} structured records across "
                        f"{len(page_contents)} page(s)."
                    )
                    st.info(f"Markdown report: `{readme_path}`")
                    st.info(
                        f"SQLite database updated: `{settings.database_path}` "
                        f"({inserted} rows inserted)"
                    )

                    download_columns = st.columns(3)
                    with download_columns[0]:
                        with open(readme_path, "rb") as markdown_file:
                            st.download_button(
                                "Download Markdown",
                                data=markdown_file,
                                file_name=readme_path.name,
                                mime="text/markdown",
                                use_container_width=True,
                            )
                    with download_columns[1]:
                        with open(csv_path, "rb") as csv_file:
                            st.download_button(
                                "Download CSV",
                                data=csv_file,
                                file_name=csv_path.name,
                                mime="text/csv",
                                use_container_width=True,
                            )
                    with download_columns[2]:
                        with open(json_path, "rb") as json_file:
                            st.download_button(
                                "Download JSON",
                                data=json_file,
                                file_name=json_path.name,
                                mime="application/json",
                                use_container_width=True,
                            )

                    if records:
                        st.subheader("Structured Records")
                        dataframe = pd.DataFrame(records)
                        st.dataframe(dataframe, use_container_width=True)

                    if page_contents:
                        st.subheader("Page Content Preview")
                        preview_page = page_contents[0]
                        if preview_page.title:
                            st.markdown(f"**Title:** {preview_page.title}")
                        if preview_page.meta_description:
                            st.markdown(
                                f"**Meta description:** {preview_page.meta_description}"
                            )
                        if preview_page.markdown_content:
                            st.markdown(preview_page.markdown_content[:5000])

                    with st.expander("View Page Analysis Summary"):
                        for idx, analysis in enumerate(analyses, start=1):
                            st.markdown(f"**Page {idx} ({analysis.strategy})**")
                            st.json(
                                {
                                    "container_selector": analysis.container_selector,
                                    "field_selectors": analysis.field_selectors,
                                    "next_page_url": analysis.next_page_url,
                                    "reasons": analysis.reasons,
                                }
                            )
                else:
                    st.warning(
                        "Scraping finished, but no structured records or page content were found."
                    )
            except Exception as exc:
                st.error(f"An error occurred during scraping: {exc}")
    else:
        if url:
            st.error("Please choose at least one core field or provide extra fields.")
