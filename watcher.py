#!/usr/bin/env python3
"""
SIP Elfak Bot - Strict two-phase scraper with full content extraction
Phase 1: Collect article URLs from list pages
Phase 2: Fetch and parse each article page completely
"""

import asyncio
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set
from urllib.parse import unquote, urljoin, urlparse
from zoneinfo import ZoneInfo

import httpx
from selectolax.parser import HTMLParser

# Serbia timezone, including summer time (needs the tzdata package on Windows)
SERBIA_TZ = ZoneInfo("Europe/Belgrade")


# Configuration
BASE_URL = "https://sip.elfak.ni.ac.rs"

# Category slug (as it appears in article URLs) -> name shown in Discord
CATEGORY_NAMES = {
    "nastava": "Настава",
    "kalendar": "Календар",
    "polaganje-ispita": "Полагање испита",
    "kolokvijumi": "Колоквијуми",
    "upis-naredne-godine-oas": "Упис наредне године (ОАС)",
    "mas": "МАС",
    "das": "ДАС",
    "obrasci": "Обрасци",
    "literatura": "Литература",
    "rezultati": "Резултати",
    "konkursi": "Конкурси",
    "ostalo": "Остало",
    "pomoc": "Помоћ",
    "kursevi": "Курсеви",
    "en-bachelor-studies": "Bachelor studies",
    "en-master-studies": "Master studies",
}
HOME_CATEGORY = "Насловна"

# Category listings to scan besides the home page
WATCHED_CATEGORIES = [
    "nastava", "kalendar", "polaganje-ispita", "kolokvijumi",
    "upis-naredne-godine-oas", "mas", "das", "obrasci",
    "konkursi", "ostalo", "kursevi",
]
LIST_PAGES = [{"url": f"{BASE_URL}/", "category": HOME_CATEGORY}] + [
    {"url": f"{BASE_URL}/category/{slug}", "category": CATEGORY_NAMES[slug]}
    for slug in WATCHED_CATEGORIES
]

STATE_FILE = Path("state.json")
DISCORD_WEBHOOK = os.getenv("DISCORD_WEBHOOK")
RATE_LIMIT_SLEEP = 0.5  # seconds between article fetches
DISCORD_SEND_DELAY = 2.0  # seconds between Discord webhook posts (avoid rate limits)
DISCORD_MAX_ATTEMPTS = 4  # tries per message on rate limits and server errors
MAX_INITIAL_POSTS = 3  # articles announced when there is no state yet
CUTOFF_DATE = datetime(2025, 12, 1, tzinfo=SERBIA_TZ)  # Only fetch articles after this date
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

EMBED_DESCRIPTION_LIMIT = 4096
TRUNCATION_NOTE = "\n\n*(Остатак текста је на страници СИП-а)*"


# Serbian month name mapping (both full and abbreviated)
SERBIAN_MONTHS = {
    "јануар": 1, "јан": 1,
    "фебруар": 2, "феб": 2,
    "март": 3, "мар": 3,
    "април": 4, "апр": 4,
    "мај": 5,
    "јун": 6,
    "јул": 7,
    "август": 8, "авг": 8,
    "септембар": 9, "сеп": 9,
    "октобар": 10, "окт": 10,
    "новембар": 11, "нов": 11,
    "децембар": 12, "дец": 12,
}


class Article:
    """Represents a fully parsed article"""

    def __init__(self, url: str, title: str, date: Optional[str], content: str, image_url: Optional[str] = None, category: Optional[str] = None):
        self.url = url
        self.title = title
        self.date = date
        self.content = content
        self.image_url = image_url
        self.category = category
        self.duplicate_urls: List[str] = []  # other URLs carrying the same article

    def __repr__(self):
        return f"Article(url={self.url}, title={self.title[:40]}...)"


class PageMissing(Exception):
    """The site answered that a page does not exist"""


def load_state() -> Set[str]:
    """
    Load seen article URLs from state file.
    A missing file means a first run. A damaged one raises, because treating it
    as empty would announce old articles again.
    """
    if not STATE_FILE.exists():
        return set()
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    seen_urls = data.get("seen_urls") if isinstance(data, dict) else None
    if not isinstance(seen_urls, list):
        raise ValueError(f"{STATE_FILE} has no 'seen_urls' list")
    return set(seen_urls)


def save_state(seen_urls: Set[str]):
    """Save seen article URLs to state file (atomically; errors are not hidden)"""
    temp_file = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump({
            "seen_urls": sorted(seen_urls),
            "last_checked": datetime.now(timezone.utc).isoformat()
        }, f, indent=2, ensure_ascii=False)
    os.replace(temp_file, STATE_FILE)


async def fetch_page(client: httpx.AsyncClient, url: str) -> Optional[str]:
    """
    Fetch a page with retries and proper error handling
    Returns None if it could not be fetched, raises PageMissing on 404/410
    """
    for attempt in range(3):
        try:
            resp = await client.get(url, timeout=15.0, follow_redirects=True)
            if resp.status_code in (404, 410):
                raise PageMissing(url)
            resp.raise_for_status()
            return resp.text
        except PageMissing:
            raise
        except Exception as e:
            print(f"⚠️  Fetch error (attempt {attempt + 1}/3): {url} - {e}")
            if attempt == 2:
                return None
            await asyncio.sleep(1.5 ** attempt)
    return None


def extract_article_urls(html: str, base_url: str) -> List[str]:
    """
    Phase 1: Extract ONLY article URLs from list page
    Returns normalized absolute URLs matching /article/ pattern, in page order
    """
    urls = {}
    tree = HTMLParser(html)

    # Find all links containing /article/
    for link in tree.css("a[href*='/article/']"):
        href = link.attributes.get("href") or ""

        # Normalize to absolute URL
        absolute_url = urljoin(base_url, href)

        # Validate it's a proper article URL
        if "/article/" in urlparse(absolute_url).path:
            urls[absolute_url] = None

    return list(urls)


def category_for(url: str, fallback: str) -> str:
    """Name the category from the article URL (/article/<slug>/...)"""
    parts = urlparse(url).path.strip("/").split("/")
    if len(parts) >= 3 and parts[0] == "article":
        return CATEGORY_NAMES.get(parts[1], fallback)
    return fallback


def parse_serbian_date(date_string: str) -> Optional[datetime]:
    """
    Parse the date formats the site may use: "Пон, 24. Нов, 2025. у 13:52",
    "24.11.2025." or ISO 8601
    Returns datetime object or None if parsing fails
    """
    if not date_string:
        return None
    text = date_string.strip()

    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=SERBIA_TZ)
    except ValueError:
        pass

    day = month = year = None
    named = re.search(r'(\d{1,2})\.\s*([^\W\d_]+).*?(\d{4})', text)
    if named:
        day, year = int(named.group(1)), int(named.group(3))
        month = SERBIAN_MONTHS.get(named.group(2).lower())
    if not month:
        numeric = re.search(r'(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})', text)
        if numeric:
            day, month, year = (int(part) for part in numeric.groups())

    if month:
        time_match = re.search(r'(\d{1,2}):(\d{2})', text)
        hour, minute = (int(part) for part in time_match.groups()) if time_match else (0, 0)
        try:
            return datetime(year, month, day, hour, minute, tzinfo=SERBIA_TZ)
        except ValueError:
            pass

    print(f"      ⚠️  Failed to parse date: '{date_string}'")
    return None


def is_article_recent(date_string: Optional[str]) -> bool:
    """
    Check if article is after CUTOFF_DATE
    Returns True if date is after cutoff or if date cannot be parsed (assume recent)
    """
    parsed_date = parse_serbian_date(date_string) if date_string else None

    if not parsed_date:
        # Couldn't parse - assume it's recent to be safe
        return True

    return parsed_date >= CUTOFF_DATE


def extract_date(tree: HTMLParser) -> Optional[str]:
    """
    Extract date from article page
    Looks for dd.mm.yyyy. format or ISO dates
    """
    # Strategy 1: Look for Serbian date format (dd.mm.yyyy.)
    date_pattern = re.compile(r'\b(\d{1,2}\.\s?\d{1,2}\.\s?\d{4}\.?)\b')

    # Check meta tags first
    for meta in tree.css("meta[property='article:published_time'], meta[name='date'], meta[itemprop='datePublished']"):
        content = meta.attributes.get("content", "")
        if content:
            return content

    # Check time tags
    time_tag = tree.css_first("time")
    if time_tag:
        dt_attr = time_tag.attributes.get("datetime")
        if dt_attr:
            return dt_attr
        time_text = time_tag.text(strip=True)
        if time_text:
            return time_text

    # Search in common date containers
    for selector in ["[class*='date']", "[class*='Date']", "[class*='datum']", "[class*='published']"]:
        elem = tree.css_first(selector)
        if elem:
            text = elem.text(strip=True)
            match = date_pattern.search(text)
            if match:
                return match.group(1)

    # Last resort: search entire page for date near top
    body_text = tree.body.text() if tree.body else ""
    first_500_chars = body_text[:500]
    match = date_pattern.search(first_500_chars)
    if match:
        return match.group(1)

    return None


# --- HTML to Discord Markdown -------------------------------------------------
#
# The article body is walked once, in document order. Text is collected into
# "runs" of (text, is_bold, link_target) and turned into Markdown one line at a
# time, so formatting is applied to exactly the text that carried it.

SKIPPED_TAGS = {"script", "style", "noscript", "nav", "footer", "aside", "iframe", "form"}
HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCK_TAGS = {
    "address", "article", "blockquote", "caption", "center", "dd", "div", "dl", "dt",
    "figcaption", "figure", "header", "hr", "main", "ol", "p", "pre", "section", "ul",
}
# "Read more" links that carry no information
SKIPPED_LABELS = {"opširnije", "više", "detaljnije", "pročitaj više"}
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg")
URL_LABEL_PATTERN = re.compile(r'(?:https?://|www\.)\S+', re.IGNORECASE)


def resolve_link(href: str) -> Optional[str]:
    """
    Turn an href into a link target worth posting: an absolute web URL or a
    mailto: address. Returns None for anything that should stay plain text.
    """
    href = href.strip()
    if not href or href.startswith("#"):
        return None
    if href.lower().startswith("mailto:"):
        address = unquote(href[len("mailto:"):].split("?")[0]).strip()
        return f"mailto:{address}" if address else None
    if href.lower().startswith("www."):
        href = "https://" + href
    url = urljoin(BASE_URL, href)
    if urlparse(url).scheme not in ("http", "https"):
        return None
    return url.replace(" ", "%20")


def render_emphasis(runs) -> str:
    """Join runs, putting ** around each unbroken stretch of bold text"""
    stretches = []  # [text, is_bold]
    for index, (text, bold, _) in enumerate(runs):
        if not text.strip():
            # Space between two bold words belongs to the same bold stretch
            following = next((r[1] for r in runs[index + 1:] if r[0].strip()), False)
            bold = bool(stretches) and stretches[-1][1] and following
        if stretches and stretches[-1][1] == bold:
            stretches[-1][0] += text
        else:
            stretches.append([text, bold])

    result = ""
    for text, bold in stretches:
        core = text.strip()
        if bold and any(char.isalnum() for char in core):
            # Discord needs the markers to touch the text, so spaces go outside
            lead = text[:len(text) - len(text.lstrip())]
            trail = text[len(text.rstrip()):]
            text = f"{lead}**{core}**{trail}"
        result += text
    return result


def render_link(runs, target: str) -> str:
    """Render the runs of one link as Markdown that Discord will make clickable"""
    plain = "".join(run[0] for run in runs)
    label = plain.strip()
    if not label:
        return plain
    lead = plain[:len(plain) - len(plain.lstrip())]
    trail = plain[len(plain.rstrip()):]
    text = render_emphasis(runs).strip()

    if target.startswith("mailto:"):
        # Discord has no masked mail links
        address = target[len("mailto:"):]
        if label.lower() != address.lower():
            text = f"{text} ({address})"
    elif URL_LABEL_PATTERN.fullmatch(label):
        # Discord won't render [url](url); a bare URL is clickable by itself
        text = f"**{target}**" if "**" in text else target
    else:
        text = text.replace("[", "(").replace("]", ")")
        url = target.replace("(", "%28").replace(")", "%29")
        text = f"[{text}]({url})"
    return f"{lead}{text}{trail}"


def render_line(runs) -> str:
    """Turn the runs of one line into Markdown"""
    runs = [(re.sub(r'\s+', ' ', text), bold, target) for text, bold, target in runs]

    groups = []  # [link_target, runs]
    for index, run in enumerate(runs):
        target = run[2]
        if not run[0].strip() and groups and groups[-1][0] and groups[-1][0] != target:
            # A space between two pieces of the same link stays inside it
            following = next((r for r in runs[index + 1:] if r[0].strip()), None)
            if following and following[2] == groups[-1][0]:
                target = groups[-1][0]
        if groups and groups[-1][0] == target:
            groups[-1][1].append(run)
        else:
            groups.append([target, [run]])

    line = ""
    previous_target = None
    for target, group in groups:
        piece = render_link(group, target) if target else render_emphasis(group)
        if not piece:
            continue
        if line and not line[-1].isspace() and not piece[0].isspace():
            # Keep neighbouring links, URLs and bold markers from running together
            if ((target and previous_target)
                    or (line.endswith("**") and piece.startswith("**"))
                    or (piece.startswith(("http", "**http")) and line[-1].isalnum())
                    or (re.search(r'https?://[^\s)]+$', line) and piece[0].isalnum())):
                line += " "
        line += piece
        previous_target = target

    return re.sub(r' {2,}', ' ', line).strip()


class MarkdownBuilder:
    """Collects runs of text into lines and paragraphs"""

    def __init__(self):
        self.lines: List[str] = []
        self.runs = []
        self.prefix = ""
        self.list_depth = 0

    def add(self, text: str, bold: bool, target: Optional[str]):
        self.runs.append((text, bold, target))

    def add_line(self, line: str):
        self.lines.append(self.prefix + line)
        self.prefix = ""

    def break_line(self, paragraph: bool = False):
        line = render_line(self.runs)
        self.runs = []
        if line:
            self.add_line(line)
        # List items stay together, whatever markup they contain
        if paragraph and not self.list_depth and self.lines and self.lines[-1]:
            self.lines.append("")

    def result(self) -> str:
        self.break_line()
        return "\n".join(self.lines).strip()


def is_unwanted(node) -> bool:
    """Navigation, sidebars, comments and the page's own heading"""
    classes = node.attributes.get("class") or ""
    if "sidebar" in classes or "nav" in classes:
        return True
    return bool({"comments", "heading-about", "section-heading"} & set(classes.split()))


def walk(node, builder: MarkdownBuilder, bold: bool = False, target: Optional[str] = None):
    """Add everything inside a node to the builder, in document order"""
    for child in node.iter(include_text=True):
        tag = child.tag

        if tag == "-text":
            builder.add(child.text(deep=False) or "", bold, target)
        elif tag.startswith(("_", "-", "!")) or tag in SKIPPED_TAGS or is_unwanted(child):
            continue
        elif tag == "br":
            builder.add(" ", bold, target)
        elif tag in ("strong", "b"):
            walk(child, builder, True, target)
        elif tag == "a":
            walk_link(child, builder, bold)
        elif tag == "table":
            builder.break_line(paragraph=True)
            for row in table_rows(child):
                builder.add_line(row)
            builder.break_line(paragraph=True)
        elif tag == "li":
            builder.break_line()
            builder.prefix = "• "
            builder.list_depth += 1
            walk(child, builder, bold, target)
            builder.break_line()
            builder.list_depth -= 1
            builder.prefix = ""
        elif tag in HEADING_TAGS:
            if child.text(strip=True).lower() not in SKIPPED_LABELS:
                builder.break_line(paragraph=True)
                walk(child, builder, True, target)
                builder.break_line(paragraph=True)
        elif tag in BLOCK_TAGS:
            builder.break_line(paragraph=True)
            walk(child, builder, bold, target)
            builder.break_line(paragraph=True)
        else:
            # Inline or unknown elements: never drop their content
            walk(child, builder, bold, target)


def walk_link(link, builder: MarkdownBuilder, bold: bool):
    """Add a link, remembering its target for the text inside it"""
    label = " ".join(link.text().split())
    if label.lower() in SKIPPED_LABELS:
        return
    target = resolve_link(link.attributes.get("href") or "")

    if label:
        walk(link, builder, bold, target)
    elif target and link.css_first("img") and not urlparse(target).path.lower().endswith(IMAGE_EXTENSIONS):
        # An icon-only link, e.g. a PDF symbol: post the address itself
        builder.add(f" {target} ", bold, None)


def render_inline(node) -> str:
    """Render an element (such as a table cell) on a single line"""
    builder = MarkdownBuilder()
    walk(node, builder)
    return " ".join(line for line in builder.result().split("\n") if line)


def table_rows(table) -> List[str]:
    """Discord has no tables: one line per row, cells separated by " | " """
    rows = []
    for child in table.iter():
        if child.tag in ("thead", "tbody", "tfoot"):
            rows.extend(table_rows(child))
        elif child.tag == "tr":
            cells = [render_inline(cell) for cell in child.iter() if cell.tag in ("td", "th")]
            if any(cells):
                rows.append(" | ".join(cells))
        elif child.tag == "caption":
            rows.append(render_inline(child))
    return [row for row in rows if row]


def render_markdown(container) -> str:
    """Convert the contents of an element to Discord Markdown"""
    builder = MarkdownBuilder()
    walk(container, builder)
    return builder.result()


def extract_content(tree: HTMLParser) -> str:
    """Find the article body (SIP layout first, then generic ones) and convert it"""
    for selector in [".col-md-9 .col-lg-12", ".col-lg-12", ".col-md-9", "article", ".entry-content", "main"]:
        container = tree.css_first(selector)
        if container:
            content = render_markdown(container)
            if content:
                return content
    return ""


async def parse_article_page(client: httpx.AsyncClient, url: str, category: str) -> Optional[Article]:
    """
    Phase 2: Fetch and fully parse an article page
    Returns Article with title, date, and normalized content
    """
    html = await fetch_page(client, url)
    if not html:
        print(f"❌ Failed to fetch article: {url}")
        return None

    tree = HTMLParser(html)

    # Extract title - SIP specific: look for .section-heading h3 first
    title = None

    # Try SIP-specific structure first
    section_heading = tree.css_first(".section-heading h3, .section-heading h2, .section-heading h1")
    if section_heading:
        title = section_heading.text(strip=True)

    # Fallback to standard h1/h2
    if not title:
        h1 = tree.css_first("h1")
        if h1:
            title = h1.text(strip=True)

    if not title:
        h2 = tree.css_first("h2")
        if h2:
            title = h2.text(strip=True)

    if not title:
        meta_title = tree.css_first("meta[property='og:title'], meta[name='title']")
        if meta_title:
            title = (meta_title.attributes.get("content") or "").strip()

    if not title:
        title = "Без наслова"

    # Extract date - SIP specific: look in col-lg-4 text-right
    date = None
    date_container = tree.css_first(".col-lg-4.text-right, [class*='text-right']")
    if date_container:
        date_text = date_container.text(strip=True)
        if date_text and any(char.isdigit() for char in date_text):
            date = date_text
            print(f"   📅 Extracted date: {date}")

    # Fallback to generic date extraction
    if not date:
        date = extract_date(tree)
        if date:
            print(f"   📅 Extracted date (fallback): {date}")

    # Extract image - look for main content images
    image_url = None
    content_container = tree.css_first(".col-md-9 .col-lg-12, .col-lg-12, .col-md-9")
    if content_container:
        img = content_container.css_first("img")
        if img:
            src = img.attributes.get("src") or ""
            if src:
                # Make absolute URL
                image_url = urljoin(BASE_URL, src).replace(" ", "%20")

    content = extract_content(tree)

    # If content is still empty after all extraction attempts
    if not content:
        if image_url:
            print(f"⚠️  No text content extracted, but image found: {url}")
            content = "(Погледајте слику испод)"
        else:
            print(f"⚠️  No content or image extracted from: {url}")
            content = "(Садржај није доступан)"

    return Article(url=url, title=title, date=date, content=content, image_url=image_url, category=category)


# --- Discord ------------------------------------------------------------------

def truncate_content(content: str, limit: int = EMBED_DESCRIPTION_LIMIT) -> str:
    """Shorten content to fit an embed without cutting a link or bold text in half"""
    if len(content) <= limit:
        return content
    room = limit - len(TRUNCATION_NOTE)

    # Prefer to stop after a paragraph, then after a line, then between words
    cut_at = content.rfind("\n\n", 0, room)
    if cut_at < room // 2:
        cut_at = content.rfind("\n", 0, room)
    if cut_at < room // 2:
        cut_at = content.rfind(" ", 0, room)
        if cut_at < 0:
            cut_at = room
        for span in re.finditer(r'\[[^\]\n]*\]\([^)\s]*\)|\*\*[^\n]+?\*\*|https?://\S+', content):
            if span.start() < cut_at < span.end():
                cut_at = span.start()
                break

    return content[:cut_at].rstrip() + TRUNCATION_NOTE


def build_embed(article: Article) -> dict:
    """Rich embed for one article"""
    parsed_date = parse_serbian_date(article.date) if article.date else None
    timestamp = (parsed_date or datetime.now(timezone.utc)).isoformat()

    embed = {
        "author": {
            "name": "SIP Elfak",
            "url": BASE_URL,
        },
        "title": article.title[:256],
        "url": article.url,
        "description": truncate_content(article.content),
        "color": 0x0099FF,  # Brighter blue
        "timestamp": timestamp,
    }

    # Add metadata fields (date + category)
    fields = []
    if article.date:
        fields.append({
            "name": "📅 Објављено",
            "value": article.date[:1024],
            "inline": True
        })
    if article.category:
        fields.append({
            "name": "📂 Категорија",
            "value": article.category,
            "inline": True
        })

    if fields:
        embed["fields"] = fields

    # Add image or thumbnail
    if article.image_url:
        # If content is minimal (just image post), use large image
        if len(article.content) < 100:
            embed["image"] = {"url": article.image_url}
        else:
            # Otherwise use thumbnail to save space
            embed["thumbnail"] = {"url": article.image_url}

    embed["footer"] = {
        "text": "SIP Elfak Bot"
    }
    return embed


async def post_webhook(client: httpx.AsyncClient, embed: dict) -> Optional[httpx.Response]:
    """
    Post one embed, waiting out rate limits and server errors
    Returns the last response, or None if there was none
    """
    payload = {
        "embeds": [embed],
        "username": "Elfak SIP",
        "avatar_url": "https://yt3.googleusercontent.com/ytc/AIdro_n4cTULTyyibS74QLgtHRRfo6p35NRl1xOp_jlxtqgjYQ=s900-c-k-c0x00ffffff-no-rj"
    }
    response = None
    for attempt in range(DISCORD_MAX_ATTEMPTS):
        wait = 2.0 ** attempt
        try:
            response = await client.post(DISCORD_WEBHOOK, json=payload, timeout=10.0)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            # Nothing was delivered, so trying again is safe
            print(f"⚠️  Could not reach Discord: {type(e).__name__}")
            response = None
        except httpx.HTTPError as e:
            # The message may have arrived; leave any retry to the next run
            print(f"⚠️  No answer from Discord: {type(e).__name__}")
            return None
        else:
            if response.status_code == 429:
                try:
                    wait = float(response.json().get("retry_after", 5))
                except (ValueError, TypeError, AttributeError):
                    wait = 5.0
                print(f"⚠️  Discord rate limit hit! Waiting {wait}s...")
            elif response.status_code >= 500:
                print(f"⚠️  Discord server error {response.status_code}")
            else:
                return response
        if attempt + 1 < DISCORD_MAX_ATTEMPTS:
            await asyncio.sleep(min(wait, 60.0))
    return response


async def send_discord_message(client: httpx.AsyncClient, article: Article) -> str:
    """
    Send article to Discord via webhook
    Returns "sent", "failed" (retry next run) or "webhook_rejected"
    """
    response = await post_webhook(client, build_embed(article))

    if response is not None and response.status_code == 400:
        # Discord refused the content itself, so the same message would fail
        # on every run. Announce just the title and link instead.
        print(f"⚠️  Discord rejected the embed: {response.text}")
        response = await post_webhook(client, {
            "title": article.title[:256],
            "url": article.url,
            "description": TRUNCATION_NOTE.strip(),
        })

    if response is None:
        print("❌ Failed to send Discord message")
        return "failed"
    if response.is_success:
        print(f"✅ Discord message sent: {article.title[:50]}")
        return "sent"
    print(f"❌ Discord webhook HTTP error {response.status_code}: {response.text}")
    return "webhook_rejected" if response.status_code in (401, 403, 404) else "failed"


# --- Main flow ----------------------------------------------------------------

async def collect_article_urls(client: httpx.AsyncClient, problems: List[str]) -> Dict[str, str]:
    """Phase 1: map every listed article URL to its category"""
    found: Dict[str, str] = {}
    for source in LIST_PAGES:
        list_url, category = source["url"], source["category"]
        print(f"🔍 Scanning: {list_url} ({category})")
        try:
            html = await fetch_page(client, list_url)
        except PageMissing:
            html = None
        if html is None:
            problems.append(f"Could not fetch list page {list_url}")
            continue
        urls = extract_article_urls(html, BASE_URL)
        print(f"   Found {len(urls)} article URLs")
        if not urls:
            problems.append(f"No article links on {list_url} (has the site changed?)")
        for url in urls:
            found.setdefault(url, category_for(url, category))
    return found


async def run(client: httpx.AsyncClient, seen_urls: Set[str], problems: List[str]):
    """Find new articles, post them, and record each one as soon as it is posted"""
    first_run = not seen_urls

    print("\n📋 PHASE 1: Collecting article URLs...")
    found = await collect_article_urls(client, problems)
    print(f"📊 Total unique article URLs: {len(found)}")

    if first_run and problems:
        # Articles on a missed page would look brand new on the next run
        problems.append("First run needs every list page; nothing was posted or saved")
        return

    new_urls = [url for url in found if url not in seen_urls]
    print(f"🆕 Total new articles to process: {len(new_urls)}")
    if not new_urls:
        print("✨ No new articles found")
        return

    # Phase 2: Fetch and parse each article
    print(f"\n📰 PHASE 2: Parsing {len(new_urls)} articles...")
    articles: List[Article] = []
    skipped: Set[str] = set()  # handled without posting

    for index, url in enumerate(new_urls, 1):
        print(f"\n[{index}/{len(new_urls)}] Processing: {url}")
        article = None
        try:
            article = await parse_article_page(client, url, found[url])
            if article is None:
                problems.append(f"Could not fetch, will retry next run: {url}")
        except PageMissing:
            # Not marked as seen: it is tried again while the site still lists it
            print("⚠️  Page does not exist (yet), skipping for now")
        except Exception as e:
            problems.append(f"Could not parse {url}: {e!r}")

        if article is not None:
            print(f"   Title: {article.title[:60]}")
            print(f"   Date: {article.date or 'N/A'}")
            print(f"   Content length: {len(article.content)} chars")
            if is_article_recent(article.date):
                articles.append(article)
            else:
                print(f"   ⏭️  Skipping - article is older than {CUTOFF_DATE.date()}")
                skipped.add(url)

        if index < len(new_urls):
            await asyncio.sleep(RATE_LIMIT_SLEEP)

    # De-duplicate by title and full content (not just URL)
    unique: Dict[tuple, Article] = {}
    for article in articles:
        key = (article.title.strip().lower(), article.content.strip().lower())
        if key in unique:
            print(f"   ⏭️  Duplicate: {article.title[:60]}")
            unique[key].duplicate_urls.append(article.url)
        else:
            unique[key] = article

    # Sort articles by date (oldest first, undated last)
    latest = datetime.max.replace(tzinfo=timezone.utc)
    to_send = sorted(unique.values(), key=lambda a: parse_serbian_date(a.date) or latest)

    if first_run:
        # Announce only the newest dated articles; record the rest as seen
        dated = [a for a in to_send if parse_serbian_date(a.date)]
        to_send = dated[-MAX_INITIAL_POSTS:]
        announced = {u for a in to_send for u in [a.url, *a.duplicate_urls]}
        skipped = set(new_urls) - announced
        problems.clear()  # every article is accounted for either way
        print(f"⚡ First run: announcing only the {len(to_send)} newest articles")

    if skipped:
        seen_urls.update(skipped)
        save_state(seen_urls)

    # Send to Discord in chronological order
    print(f"\n✉️  Sending {len(to_send)} articles to Discord...")
    for index, article in enumerate(to_send, 1):
        print(f"\n[{index}/{len(to_send)}] Sending: {article.title[:60]}")
        result = await send_discord_message(client, article)

        if result == "sent":
            # Saved at once, so an interrupted run doesn't post this again
            seen_urls.update([article.url, *article.duplicate_urls])
            save_state(seen_urls)
        else:
            problems.append(f"Not posted, will retry next run: {article.url}")
            if result == "webhook_rejected":
                problems.append("Discord rejected the webhook; check DISCORD_WEBHOOK")
                break

        # Rate limit between Discord webhooks
        if index < len(to_send):
            await asyncio.sleep(DISCORD_SEND_DELAY)


async def main() -> int:
    """Main scraper execution. Returns the process exit code."""
    print("🚀 SIP Elfak Bot starting (strict two-phase architecture)...")
    print(f"⏰ Timestamp: {datetime.now(timezone.utc).isoformat()}")

    if not DISCORD_WEBHOOK:
        print("❌ DISCORD_WEBHOOK environment variable not set!")
        return 1

    try:
        seen_urls = load_state()
    except (OSError, ValueError) as e:
        print(f"❌ Cannot read {STATE_FILE}, stopping without posting: {e}")
        return 1
    print(f"📋 Loaded state: {len(seen_urls)} URLs already seen")

    problems: List[str] = []
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}) as client:
        await run(client, seen_urls, problems)

    print(f"\n📊 Total tracked: {len(seen_urls)} URLs")
    if problems:
        print(f"❌ Finished with {len(problems)} problem(s):")
        for problem in problems:
            print(f"   - {problem}")
        return 1
    print("✨ Done!")
    return 0


if __name__ == "__main__":
    # Windows consoles may not default to UTF-8, which the messages need
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted by user")
        sys.exit(130)
    except Exception as e:
        print(f"\n❌ Fatal error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
