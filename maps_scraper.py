"""
Google Maps Reviews Scraper — finding businesses with complaints about phone calls.

What it does:
  1. Opens Google Maps, searches for a query (e.g., "Massage Miami, FL").
  2. Collects links to all businesses from the search results (until the end).
  3. Visits each business, opens the "Reviews" tab, sorts by "Newest",
     scrolls and looks for complaints about poor phone response.
  4. Saves found complaints to a CSV.

Features:
  - English interface (and English keywords).
  - Human emulation: random pauses, smooth scrolling, Chrome anti-detect.
  - Resume: processed businesses are written to processed_links.txt. On restart,
    the script skips already processed links.
  - Robust selectors with fallbacks in case Google's layout changes.

Usage:  python scraper.py
"""

import csv
import os
import random
import re
import time
import urllib.parse
from datetime import datetime

from selenium import webdriver
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# =============================================================================
# CONFIGURATION
# =============================================================================
SEARCH_QUERY = "Massage Miami, FL"
OUTPUT_PATH = "problematic_reviews_massage.csv"
PROCESSED_LINKS_PATH = "processed_links_massage.txt"   # for resume after crash
ALL_LINKS_PATH = "all_firm_links_massage.txt"          # cache of collected search results
LOG_PATH = "scraper_massage.log"

MAX_FIRMS = 0        # 0 = no limit, until the end
SKIP_FIRST = 0       # which business to start from (0 = from the first one)
HEADLESS = False     # True — hide browser window

# Keyword triggers (we search for these in reviews). Case-insensitive.
KEYWORDS = [
    "missed call", "missed calls", "missed my call",
    "didn't answer", "dont answer", "do not answer", "no answer",
    "didn't pick up", "don't pick up", "never pick up", "never picked up",
    "voicemail", "voice mail",
    "didn't call back", "never called back", "no call back", "no return call",
    "hung up", "dropped the call",
    "impossible to reach", "can't reach", "couldn't reach", "hard to reach",
    "ignoring calls", "ignored my call",
    "nobody answers", "no one answers", "nobody picked up",
    "phone just rings", "keeps ringing"
]

# Compiled regex patterns (word boundaries, case-insensitive)
KEYWORD_PATTERNS = [
    (kw, re.compile(r"(?<!\w)" + re.escape(kw) + r"(?!\w)", re.IGNORECASE))
    for kw in KEYWORDS
]

# Random pause ranges (in seconds) — human emulation
PAUSE_SHORT = (0.8, 1.8)
PAUSE_MED = (2.0, 4.0)
PAUSE_LONG = (4.5, 7.5)


# =============================================================================
# UTILITIES
# =============================================================================
def log(msg: str) -> None:
    """Print to console + write to log file."""
    stamp = datetime.now().strftime("%H:%M:%S")
    line = f"[{stamp}] {msg}"
    print(line)
    try:
        with open(LOG_PATH, mode="a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def human_pause(bounds=PAUSE_MED) -> None:
    """Random pause — human emulation."""
    time.sleep(random.uniform(*bounds))


def load_set_from_file(path: str) -> set:
    if not os.path.exists(path):
        return set()
    with open(path, mode="r", encoding="utf-8") as f:
        return {line.strip() for line in f if line.strip()}


def append_line(path: str, line: str) -> None:
    with open(path, mode="a", encoding="utf-8") as f:
        f.write(line + "\n")


# =============================================================================
# CSV (buffered writer — one open file for the entire runtime)
# =============================================================================
class CsvWriter:
    def __init__(self, path: str):
        self.path = path
        new = not os.path.exists(path) or os.path.getsize(path) == 0
        self.file = open(path, mode="a", newline="", encoding="utf-8")
        self.writer = csv.writer(self.file)
        if new:
            self.writer.writerow(
                ["company_name", "author_name", "rating", "review_text", "matched_keyword"]
            )
            self.file.flush()

    def write(self, *row) -> None:
        self.writer.writerow(row)
        self.file.flush()  # so data is not lost on Ctrl+C

    def close(self) -> None:
        try:
            self.file.close()
        except OSError:
            pass


# =============================================================================
# KEYWORD MATCHING
# =============================================================================
def find_matching_keyword(text: str) -> str | None:
    if not text:
        return None
    for kw, pattern in KEYWORD_PATTERNS:
        if pattern.search(text):
            return kw
    return None


# =============================================================================
# DRIVER SETUP
# =============================================================================
def build_driver() -> webdriver.Chrome:
    """Chrome with anti-detect settings and English interface."""
    opts = Options()

    # English language — three ways at once to ensure it works
    opts.add_argument("--lang=en-US")
    opts.add_experimental_option(
        "prefs",
        {
            "intl.accept_languages": "en-US,en",
            "profile.default_content_setting_values.notifications": 2,  # block notifications
            "credentials_enable_service": False,
            "profile.password_manager_enabled": False,
        },
    )

    opts.add_argument("--window-size=1920,1080")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument("--disable-infobars")
    opts.add_argument("--disable-popup-blocking")
    opts.add_argument("--disable-notifications")

    # Hide Selenium traces
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)

    # Realistic User-Agent (Chrome on macOS)
    opts.add_argument(
        "--user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    if HEADLESS:
        opts.add_argument("--headless=new")

    driver = webdriver.Chrome(options=opts)
    driver.set_page_load_timeout(60)

    # Further mask navigator.webdriver
    try:
        driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": (
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
                    "Object.defineProperty(navigator, 'languages', {get: () => ['en-US','en']});"
                )
            },
        )
    except WebDriverException:
        pass

    return driver


# =============================================================================
# SMOOTH SCROLL (human emulation)
# =============================================================================
def smooth_scroll(driver, element=None, step: int = None, pause: float = None) -> None:
    """One scroll step — in small portions, not abruptly."""
    step = step or random.randint(350, 700)
    pause = pause or random.uniform(0.4, 0.9)
    if element is not None:
        driver.execute_script("arguments[0].scrollBy(0, arguments[1]);", element, step)
    else:
        driver.execute_script("window.scrollBy(0, arguments[0]);", step)
    time.sleep(pause)


# =============================================================================
# COLLECTING BUSINESS LINKS
# =============================================================================
def collect_search_results(driver, query: str, limit: int = 0) -> list[str]:
    """Collects links to businesses from Google Maps search results until the end."""
    log(f"🔎 Searching: {query}" + (f" (limit {limit})" if limit else " (until the end)"))
    url = f"https://www.google.com/maps/search/{urllib.parse.quote(query)}?hl=en"
    driver.get(url)
    human_pause(PAUSE_LONG)

    # Results container
    container = None
    for xp in [
        "//div[@role='feed']",
        "//div[contains(@aria-label,'Results')]",
    ]:
        try:
            container = driver.find_element(By.XPATH, xp)
            break
        except NoSuchElementException:
            continue

    seen = set()
    links: list[str] = []
    stale_attempts = 0
    MAX_STALE = 6  # how many times in a row scroll gives no new links before stopping

    while True:
        # Collect current links
        try:
            anchors = driver.find_elements(By.XPATH, "//a[contains(@href,'/place/')]")
        except WebDriverException:
            anchors = []

        added = 0
        for a in anchors:
            try:
                href = a.get_attribute("href")
            except StaleElementReferenceException:
                continue
            if href and href not in seen:
                seen.add(href)
                links.append(href)
                added += 1

        if added:
            log(f"    📍 links collected: {len(links)}")
            stale_attempts = 0
        else:
            stale_attempts += 1

        # Check for end of list
        end_markers = [
            "You've reached the end of the list",
            "No more results",
        ]
        try:
            page_text = driver.find_element(By.TAG_NAME, "body").text
            if any(m in page_text for m in end_markers):
                log("🛑 Google reported: you've reached the end of the list.")
                break
        except WebDriverException:
            pass

        if limit and len(links) >= limit:
            break
        if stale_attempts >= MAX_STALE:
            log(f"🛑 No new links appearing (collected: {len(links)}).")
            break

        # Smooth scroll of results container
        for _ in range(random.randint(3, 6)):
            if container is not None:
                smooth_scroll(driver, container)
            else:
                smooth_scroll(driver)
        human_pause(PAUSE_SHORT)

    return links[:limit] if limit else links


# =============================================================================
# PARSING A SINGLE BUSINESS
# =============================================================================
def extract_company_name(driver) -> str:
    """Tries multiple sources: H1, then title, clearing out junk."""
    for sel in ["h1.DUwDvf", "h1"]:
        try:
            el = driver.find_element(By.CSS_SELECTOR, sel)
            name = (el.text or "").strip()
            if name:
                return name
        except NoSuchElementException:
            continue

    title = driver.title or ""
    title = re.sub(
        r"\s*[–—\-]\s*Google\s*Maps.*$",
        "",
        title,
        flags=re.IGNORECASE,
    )
    return title.strip() or "Unknown"


def click_reviews_tab(driver) -> bool:
    """Open the 'Reviews' tab. Returns True if successful."""
    xpaths = [
        "//button[contains(@aria-label,'Review')]",
        "//button[contains(.,'Reviews')]",
        "//button[.//div[contains(text(),'Reviews')]]",
    ]
    for xp in xpaths:
        try:
            btn = WebDriverWait(driver, 5).until(EC.element_to_be_clickable((By.XPATH, xp)))
            try:
                btn.click()
            except ElementClickInterceptedException:
                driver.execute_script("arguments[0].click();", btn)
            human_pause(PAUSE_MED)
            return True
        except TimeoutException:
            continue
    return False


def try_sort_by_newest(driver) -> None:
    """Try to switch sorting to 'Newest' — to see fresh complaints."""
    try:
        # "Sort" button
        sort_btn = None
        for xp in [
            "//button[contains(@aria-label,'Sort')]",
            "//button[contains(.,'Sort')]",
        ]:
            try:
                sort_btn = driver.find_element(By.XPATH, xp)
                break
            except NoSuchElementException:
                continue
        if sort_btn is None:
            return

        try:
            sort_btn.click()
        except ElementClickInterceptedException:
            driver.execute_script("arguments[0].click();", sort_btn)
        human_pause(PAUSE_SHORT)

        # "Newest" menu item
        for xp in [
            "//div[@role='menuitemradio' and contains(.,'Newest')]",
            "//div[@role='menuitem' and contains(.,'Newest')]",
            "//*[self::li or self::div][contains(.,'Newest')]",
        ]:
            try:
                item = driver.find_element(By.XPATH, xp)
                try:
                    item.click()
                except ElementClickInterceptedException:
                    driver.execute_script("arguments[0].click();", item)
                human_pause(PAUSE_MED)
                return
            except NoSuchElementException:
                continue
    except WebDriverException:
        pass


def find_reviews_scroll_container(driver):
    """Finds the scrolling container with reviews."""
    candidates = driver.find_elements(
        By.CSS_SELECTOR, "div.m6QErb[aria-label], div.m6QErb.DxyBCb, div.m6QErb"
    )
    for c in candidates:
        try:
            sh = driver.execute_script("return arguments[0].scrollHeight", c)
            ch = driver.execute_script("return arguments[0].clientHeight", c)
            if sh and ch and sh > ch + 50:
                return c
        except WebDriverException:
            continue
    return candidates[0] if candidates else None


def get_review_blocks(driver):
    """Tries different review block selectors."""
    for sel in ["div.jftiEf", "div[data-review-id]", "div.jJc9Ad"]:
        blocks = driver.find_elements(By.CSS_SELECTOR, sel)
        if blocks:
            return blocks
    return []


def scroll_reviews(driver) -> int:
    """Scroll reviews to the end smoothly, with random pauses."""
    container = find_reviews_scroll_container(driver)
    last_count = 0
    stale = 0
    MAX_STALE = 5

    while True:
        blocks = get_review_blocks(driver)
        count = len(blocks)

        if count == last_count:
            stale += 1
            if stale >= MAX_STALE:
                break
        else:
            stale = 0
            last_count = count

        if container is not None:
            for _ in range(random.randint(2, 4)):
                driver.execute_script(
                    "arguments[0].scrollBy(0, arguments[1]);",
                    container,
                    random.randint(400, 900),
                )
                time.sleep(random.uniform(0.35, 0.8))
        else:
            # fallback
            if blocks:
                try:
                    driver.execute_script(
                        "arguments[0].scrollIntoView({behavior:'smooth', block:'end'});",
                        blocks[-1],
                    )
                except WebDriverException:
                    pass
            time.sleep(random.uniform(1.0, 1.8))

        human_pause(PAUSE_SHORT)

    return last_count


def expand_long_reviews(driver) -> None:
    """Click 'More' only inside review blocks."""
    try:
        driver.execute_script(
            """
            const scope = document.querySelectorAll('div.jftiEf, div[data-review-id], div.jJc9Ad');
            let clicked = 0;
            scope.forEach(block => {
                const btns = block.querySelectorAll('button.w8nwRe, button.w8Bshd, button[aria-expanded="false"]');
                btns.forEach(b => {
                    const t = (b.innerText || '').trim().toLowerCase();
                    if (t === 'more' || b.classList.contains('w8nwRe') || b.classList.contains('w8Bshd')) {
                        b.click();
                        clicked++;
                    }
                });
            });
            return clicked;
            """
        )
    except WebDriverException:
        pass
    human_pause(PAUSE_SHORT)


def extract_review_data(block) -> tuple[str, str, str]:
    """Extracts (author, rating, text) from a review block."""
    author = ""
    for sel in [".d4r55", "[class*='d4r55']", "div.TSUbDb"]:
        try:
            author = block.find_element(By.CSS_SELECTOR, sel).text.strip()
            if author:
                break
        except NoSuchElementException:
            continue

    rating = ""
    try:
        rating_el = block.find_element(By.CSS_SELECTOR, "span.kvMYJc, span[role='img'][aria-label*='star']")
        rating = rating_el.get_attribute("aria-label") or ""
    except NoSuchElementException:
        pass

    text = ""
    for sel in [".wiI7pd", "span.wiI7pd", "[class*='wiI7pd']"]:
        try:
            text = block.find_element(By.CSS_SELECTOR, sel).text.strip()
            if text:
                break
        except NoSuchElementException:
            continue

    return author, rating, text


def process_company(driver, url: str, csv_writer: CsvWriter) -> int:
    """Process one company. Returns the number of complaints found."""
    try:
        driver.get(url)
    except TimeoutException:
        log(f"  ⏱ Page load timeout, skipping.")
        return 0
    except WebDriverException as e:
        log(f"  ❌ Load error: {e}")
        return 0

    human_pause(PAUSE_MED)
    company = extract_company_name(driver)
    log(f"  🏪 {company}")

    if not click_reviews_tab(driver):
        log(f"     ⚠️  Reviews tab not found.")
        return 0

    try_sort_by_newest(driver)

    log(f"     ⏬ Scrolling reviews...")
    total = scroll_reviews(driver)

    log(f"     🔽 Expanding long reviews...")
    expand_long_reviews(driver)

    blocks = get_review_blocks(driver)
    found = 0
    for block in blocks:
        try:
            author, rating, text = extract_review_data(block)
        except StaleElementReferenceException:
            continue
        except WebDriverException:
            continue

        if not text:
            continue

        kw = find_matching_keyword(text)
        if kw:
            csv_writer.write(company, author or "—", rating, text, kw)
            found += 1

    log(f"     ✅ Viewed {total} reviews, found matches: {found}")
    return found


# =============================================================================
# MAIN
# =============================================================================
def main() -> None:
    log("=" * 60)
    log(f"▶️  Start. Query: {SEARCH_QUERY}")
    log("=" * 60)

    csv_writer = CsvWriter(OUTPUT_PATH)
    processed = load_set_from_file(PROCESSED_LINKS_PATH)
    if processed:
        log(f"🔁 Found progress file: {len(processed)} businesses already processed, skipping them.")

    driver = build_driver()
    total_found = 0

    try:
        # Link cache — so we don't have to collect search results again on restart
        cached = load_set_from_file(ALL_LINKS_PATH)
        if cached:
            all_links = list(cached)
            log(f"📁 Using link cache from {ALL_LINKS_PATH}: {len(all_links)} businesses.")
        else:
            all_links = collect_search_results(driver, SEARCH_QUERY, limit=MAX_FIRMS)
            for link in all_links:
                append_line(ALL_LINKS_PATH, link)

        log(f"📊 Total businesses collected in search: {len(all_links)}")

        to_process = [u for i, u in enumerate(all_links) if i >= SKIP_FIRST and u not in processed]
        log(f"🎯 To process: {len(to_process)} businesses (after skip/resume filter).")

        for idx, url in enumerate(to_process, start=1):
            log(f"\n[{idx}/{len(to_process)}] ────────────────────────────")
            try:
                found = process_company(driver, url, csv_writer)
                total_found += found
            except Exception as e:
                log(f"  ❌ Unexpected error on company: {e}")
            finally:
                append_line(PROCESSED_LINKS_PATH, url)

            # Pause between businesses (human emulation)
            human_pause(PAUSE_LONG)

    except KeyboardInterrupt:
        log("\n⛔ Stopped by user (Ctrl+C).")
    finally:
        csv_writer.close()
        try:
            driver.quit()
        except WebDriverException:
            pass

    log("=" * 60)
    log(f"🏁 Done. Total complaints found: {total_found}")
    log(f"📄 Result: {OUTPUT_PATH}")
    log("=" * 60)


if __name__ == "__main__":
    main()
