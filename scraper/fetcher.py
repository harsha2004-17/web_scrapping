import logging
from dataclasses import dataclass

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import ScraperSettings
from scraper.utils import polite_delay


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class FetchResult:
    """Represents HTML fetched from a specific URL."""

    url: str
    html: str
    method: str
    status_code: int | None = None


class RequestsFetcher:
    """Fetch HTML content with requests and retry support."""

    def __init__(self, settings: ScraperSettings) -> None:
        self.settings = settings
        self.session = self._build_session()

    def _build_session(self) -> requests.Session:
        retry_strategy = Retry(
            total=self.settings.max_retries,
            connect=self.settings.max_retries,
            read=self.settings.max_retries,
            backoff_factor=1,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET", "HEAD", "OPTIONS"}),
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        session = requests.Session()
        session.headers.update(self.settings.headers)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    def fetch(self, url: str) -> FetchResult:
        """Fetch a page using plain HTTP requests."""

        polite_delay(
            delay_seconds=self.settings.request_delay_seconds,
            jitter_seconds=self.settings.request_jitter_seconds,
        )
        LOGGER.info("Fetching %s with requests", url)
        response = self.session.get(url, timeout=self.settings.timeout_seconds)
        response.raise_for_status()
        return FetchResult(
            url=response.url,
            html=response.text,
            method="requests",
            status_code=response.status_code,
        )


class SeleniumFetcher:
    """Fetch HTML by rendering the page in a browser when JavaScript is required."""

    def __init__(self, settings: ScraperSettings) -> None:
        self.settings = settings

    def fetch(self, url: str) -> FetchResult:
        """Render the page in a headless browser and return the final HTML."""

        if not self.settings.allow_selenium:
            raise RuntimeError("Selenium fetching is disabled in configuration.")

        try:
            from selenium import webdriver
            from selenium.webdriver.chrome.options import Options
            from selenium.webdriver.common.by import By
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.webdriver.support.ui import WebDriverWait
        except ImportError as exc:
            raise RuntimeError(
                "Selenium is not installed. Install dependencies from requirements.txt."
            ) from exc

        polite_delay(
            delay_seconds=self.settings.request_delay_seconds,
            jitter_seconds=self.settings.request_jitter_seconds,
        )

        LOGGER.info("Fetching %s with Selenium", url)

        options = Options()
        if self.settings.selenium_headless:
            options.add_argument("--headless=new")
        options.add_argument("--disable-gpu")
        options.add_argument("--window-size=1600,1200")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument(f"--user-agent={self.settings.user_agent}")
        options.page_load_strategy = "eager"

        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(self.settings.timeout_seconds)

        try:
            driver.get(url)
            WebDriverWait(driver, self.settings.selenium_wait_seconds).until(
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
            return FetchResult(
                url=driver.current_url,
                html=driver.page_source,
                method="selenium",
                status_code=None,
            )
        finally:
            driver.quit()
