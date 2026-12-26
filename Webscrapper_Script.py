from datetime import datetime, timezone
import re
import time
import traceback
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.edge.options import Options
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import InvalidSessionIdException, WebDriverException

HOME_URL = "https://news.google.com/home?hl=en-US&gl=US&ceid=US:en"
TECH_TOPIC_URL = (
    "https://news.google.com/topics/"
    "CAAqJggKIiBDQkFTRWdvSUwyMHZNRGRqTVhZU0FtVnVHZ0pWVXlnQVAB"
    "?hl=en-US&gl=US&ceid=US:en"
)
AI_TOPIC_URL = (
    "https://news.google.com/topics/"
    "CAAqJggKIiBDQkFTRWdvSUwyMHZNRGRqTVhZU0FtVnVHZ0pWVXlnQVAB/sections/"
    "CAQiTkNBVmpsQ2dTSWdKQmtWQzFSbm9MVWhtQ2hBUWlvQ2hCSWdKQmtWQzFSbm9MVWhtQ2hBUWlvQ2hESWdKQmtWQzFSbm9MVWhtQ2hBUWlvQ2hFWUhRVUE?hl=en-US&gl=US&ceid=US:en"
)


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _recency_minutes(label: str, dt_attr: str = "") -> float:
    """Return age in minutes (smaller = newer). Unknown/N/A goes last."""
    if dt_attr:
        try:
            iso = dt_attr.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_min = (datetime.now(timezone.utc) - dt).total_seconds() / 60.0
            if age_min >= 0:
                return age_min
        except ValueError:
            pass

    s = label.strip().lower()
    if not s or s == "n/a":
        return float("inf")
    if s in {"just now", "moments ago"}:
        return 0.0
    if s == "yesterday":
        return 24 * 60.0

    m = re.search(r"(\d+)\s*(minute|min|hour|hr|day|week|month|year)s?\s*ago", s)
    if not m:
        return float("inf")

    val = float(m.group(1))
    unit = m.group(2)
    multipliers = {
        "minute": 1.0,
        "min": 1.0,
        "hour": 60.0,
        "hr": 60.0,
        "day": 1440.0,
        "week": 10080.0,
        "month": 43200.0,
        "year": 525600.0,
    }
    return val * multipliers[unit]


def _is_session_alive(driver: webdriver.Edge | None) -> bool:
    if driver is None:
        return False
    try:
        _ = driver.current_url
        return bool(driver.window_handles)
    except (InvalidSessionIdException, WebDriverException):
        return False


def _click_subtab_ai(
    driver: webdriver.Edge,
    options: Options,
) -> webdriver.Edge:
    """Click 'Artificial intelligence' subtab; recover session if Edge died."""
    if "/sections/" in driver.current_url:
        return driver

    short_wait = WebDriverWait(driver, 4)
    xpaths = [
        "//a[normalize-space()='Artificial intelligence']",
        "//button[normalize-space()='Artificial intelligence']",
        "//*[@role='tab' and contains(translate(., 'AI', 'ai'), 'artificial intelligence')]",
        "//a[contains(translate(., 'AI', 'ai'), 'artificial intelligence')]",
    ]

    for xp in xpaths:
        if not _is_session_alive(driver):
            break
        try:
            el = short_wait.until(EC.element_to_be_clickable((By.XPATH, xp)))
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", el)
            el.click()
            time.sleep(2.0)
            return driver
        except InvalidSessionIdException:
            break
        except Exception:
            continue

    print("[4d] AI subtab not clickable; trying AI section URL...", flush=True)
    if not _is_session_alive(driver):
        print("[4e] Edge session died; restarting Edge...", flush=True)
        try:
            driver.quit()
        except Exception:
            pass
        driver = webdriver.Edge(options=options)
        driver.set_page_load_timeout(30)

    driver.get(AI_TOPIC_URL)
    time.sleep(2.0)
    return driver


# Change signature annotation:
def fetch_tech_headlines_edge(limit: int = 8) -> list[tuple[int, str, str, str]]:
    options = Options()
    # options.add_argument("--headless=new")
    options.add_argument("--window-size=1440,900")
    options.add_argument("--disable-gpu")

    driver = None
    page_html = ""

    print("[1] Starting Edge...", flush=True)
    try:
        driver = webdriver.Edge(options=options)
        driver.set_page_load_timeout(30)

        print("[2] Loading Google News...", flush=True)
        driver.get(HOME_URL)
        print("[3] Current URL:", driver.current_url, flush=True)

        wait = WebDriverWait(driver, 20)
        wait.until(EC.presence_of_element_located((By.TAG_NAME, "body")))

        try:
            tech_tab = wait.until(
                EC.element_to_be_clickable((By.LINK_TEXT, "Technology"))
            )
            print("[4] Clicking Technology tab...", flush=True)
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", tech_tab)
            tech_tab.click()
            wait.until(lambda d: "/topics/" in d.current_url or "TECHNOLOGY" in d.current_url.upper())
        except Exception:
            print("[4] Tab click fallback; loading Technology URL...", flush=True)
            driver.get(TECH_TOPIC_URL)

        # Change the call site:
        print("[4b] Clicking 'Artificial intelligence' subtab...", flush=True)
        driver = _click_subtab_ai(driver, options)


        # Scroll once to encourage lazy-loaded cards/timestamps to hydrate
        driver.execute_script("window.scrollTo(0, 800);")
        time.sleep(1.5)

        print("[4c] Final URL:", driver.current_url, flush=True)
        page_html = driver.page_source
        print(f"[5] Got HTML ({len(page_html)} chars)", flush=True)
    except Exception:
        print("[ERROR] Script failed:", flush=True)
        traceback.print_exc()
        return []
    finally:
        print("[6] Closing Edge...", flush=True)
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass

    if not page_html:
        return []

    AI_KEYWORDS = (
        "artificial intelligence",
        "machine learning",
        "deep learning",
        "generative ai",
        "genai",
        "llm",
        "gpt",
        "gemini",
        "claude",
        "openai",
        "anthropic",
        "deepmind",
        "copilot",
        "chatbot",
        "agentic",
        "neural",
        "robotics",
        "automation",
        "inference",
        "gpu",
        "nvidia",
        "semiconductor",
        "chip",
        "compute",
        "algorithm",
        "deepfake",
    )

    def _ai_score(text: str) -> int:
        low = text.lower()
        score = 0
        if re.search(r"\bai\b", low):
            score += 2
        for kw in AI_KEYWORDS:
            if kw in low:
                score += 1
        return score

    soup = BeautifulSoup(page_html, "html.parser")
    scope = soup.find("main") or soup
    for noise in scope.find_all(["header", "nav", "aside", "footer"]):
        noise.decompose()

    candidate_links = scope.select(
        'a[href^="./read/"], a[href^="./articles/"], a[href*="/read/"], a[href*="/articles/"]'
    )
    print(f"[DEBUG] Found {len(candidate_links)} story link tags in <main>", flush=True)

    # entries: (age_minutes, headline, how_latest, topic)
    entries: list[tuple[float, str, str, str]] = []
    seen_headlines: set[str] = set()

    for link in candidate_links:
        headline = _clean_text(link.get_text(" ", strip=True))
        if len(headline) < 20 or headline in seen_headlines:
            continue

        how_latest = "N/A"
        dt_attr = ""
        parent = link.parent
        for _ in range(6):
            if parent is None:
                break
            time_tag = parent.find("time")
            if time_tag:
                how_latest = _clean_text(time_tag.get_text(" ", strip=True)) or "N/A"
                dt_attr = (time_tag.get("datetime") or "").strip()
                break
            parent = parent.parent

        seen_headlines.add(headline)
        age = _recency_minutes(how_latest, dt_attr)
        topic = "AI Topic" if _ai_score(headline) > 0 else "Non AI Topic"
        entries.append((age, headline, how_latest, topic))

    ai_entries = [e for e in entries if e[3] == "AI Topic"]
    non_ai_entries = [e for e in entries if e[3] != "AI Topic"]

    ai_entries.sort(key=lambda item: item[0])
    non_ai_entries.sort(key=lambda item: item[0])

    # Reserve up to half the table for AI when available; fill remaining slots by recency
    ai_quota = min(len(ai_entries), max(4, limit // 2))
    selected = ai_entries[:ai_quota]
    remaining = limit - len(selected)
    if remaining > 0:
        leftovers = ai_entries[ai_quota:] + non_ai_entries
        leftovers.sort(key=lambda item: item[0])
        selected.extend(leftovers[:remaining])

    # Final output sorted strictly by how latest (newest first)
    selected.sort(key=lambda item: item[0])

    print(
        f"[DEBUG] AI Topic: {len(ai_entries)} | Non AI Topic: {len(non_ai_entries)} | Quota: {ai_quota}",
        flush=True,
    )

    return [
        (idx, headline, how_latest, topic)
        for idx, (_, headline, how_latest, topic) in enumerate(selected, start=1)
    ]




def print_table(rows: list[tuple[int, str, str, str]]) -> None:
    if not rows:
        print("No headlines extracted.")
        return

    col_num, col_head, col_time, col_topic = "News #", "Headlines", "how latest", "Topic"
    w_num = max(len(col_num), *(len(str(r[0])) for r in rows))
    w_head = min(max(len(col_head), *(len(r[1]) for r in rows)), 85)
    w_time = max(len(col_time), *(len(r[2]) for r in rows))
    w_topic = max(len(col_topic), *(len(r[3]) for r in rows))

    def fmt_row(n: str, h: str, t: str, top: str) -> str:
        h_disp = h if len(h) <= w_head else h[: w_head - 1] + "…"
        return (
            f"{n:<{w_num}} , {h_disp:<{w_head}} , "
            f"{t:<{w_time}} , {top:<{w_topic}}"
        )

    header = fmt_row(col_num, col_head, col_time, col_topic)
    print(header)
    print("-" * len(header))
    for num, headline, how_latest, topic in rows:
        print(fmt_row(str(num), headline, how_latest, topic))



if __name__ == "__main__":
    headlines = fetch_tech_headlines_edge(limit=5)
    print_table(headlines)
