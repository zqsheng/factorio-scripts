"""Tools for collecting grounded Factorio knowledge."""

import re
from pathlib import Path

from langchain_core.tools import tool
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parents[2]


@tool
def search_factorio_files(query: str) -> str:
    """Search repository text files for a keyword."""
    if not query.strip():
        return "The search query is empty."

    matches = []
    for path in ROOT_DIR.rglob("*"):
        if not path.is_file() or ".git" in path.parts or ".venv" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if query.lower() in text.lower():
            matches.append(str(path.relative_to(ROOT_DIR)))
        if len(matches) >= 20:
            break

    return "\n".join(matches) if matches else "No matching files found."


@tool
def read_factorio_file(relative_path: str) -> str:
    """Read a small text file from the repository for grounded evidence."""
    candidate = (ROOT_DIR / relative_path).resolve()
    try:
        candidate.relative_to(ROOT_DIR)
    except ValueError:
        return "The requested path is outside the repository."

    if not candidate.is_file():
        return "The requested repository file was not found."
    try:
        text = candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return "The requested file is not readable text."
    return text[:16000]


@tool
def fetch_webpage(url: str) -> str:
    """Open an HTTP(S) page in a headless browser and return rendered text."""
    if not url or not url.startswith(("http://", "https://")):
        return "Please provide an http:// or https:// URL."

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 2200})
            page.goto(url, wait_until="networkidle", timeout=30000)
            text = page.locator("body").inner_text()
            browser.close()
    except (PlaywrightError, PlaywrightTimeoutError) as exc:  # pragma: no cover
        return f"Failed to open URL in browser: {exc}"

    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return "No readable text was found on this page."
    return cleaned[:20000]


@tool
def read_webpage(url: str) -> str:
    """Fetch a page and return its readable text."""
    return fetch_webpage(url)


FACTORIO_TOOLS = [
    search_factorio_files,
    read_factorio_file,
    fetch_webpage,
    read_webpage,
]
