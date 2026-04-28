from dataclasses import dataclass, field
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


@dataclass(slots=True)
class ScraperSettings:
    """Central configuration for the scraper application."""

    timeout_seconds: int = 20
    request_delay_seconds: float = 1.5
    request_jitter_seconds: float = 0.5
    max_retries: int = 3
    max_pages: int = 10
    allow_selenium: bool = True
    selenium_headless: bool = True
    selenium_wait_seconds: int = 12
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
    data_dir: Path = DATA_DIR
    database_name: str = "scraped_data.sqlite3"
    table_name: str = "scraped_records"
    log_level: str = "INFO"
    headers: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.headers:
            self.headers = {
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
                "Connection": "keep-alive",
                "Cache-Control": "no-cache",
            }
        self.data_dir.mkdir(parents=True, exist_ok=True)

    @property
    def database_path(self) -> Path:
        return self.data_dir / self.database_name
