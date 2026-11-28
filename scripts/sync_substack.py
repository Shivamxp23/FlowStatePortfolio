#!/usr/bin/env python3
"""Sync Token By Token Substack RSS posts into index.html and assets/blogs/."""

from __future__ import annotations

import argparse
import email.utils
import html
import io
import os
import re
import ssl
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont, ImageOps

DEFAULT_FEED_URL = "https://tokenbytoken30.substack.com/feed"
START_MARKER = "<!-- BLOGS:START -->"
END_MARKER = "<!-- BLOGS:END -->"
CARD_WIDTH = 1200
CARD_HEIGHT = 750
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; FlowStateBlogSync/1.0; "
        "+https://github.com/Shivamxp23/FlowStatePortfolio)"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

NS = {
    "content": "http://purl.org/rss/1.0/modules/content/",
    "media": "http://search.yahoo.com/mrss/",
    "dc": "http://purl.org/dc/elements/1.1/",
}

TAG_COLOR_CLASSES = ("claude", "weave", "comfy", "replit", "aframe")

TOPIC_RULES: list[tuple[tuple[str, ...], list[tuple[str, str]]]] = [
    (
        ("privacy", "secret", "data", "confidential", "leak"),
        [("Privacy", "aframe"), ("AI Models", "weave")],
    ),
    (
        ("security", "password", "bank", "auth", "credential", "hack", "phish"),
        [("AI Agents", "claude"), ("Security", "weave")],
    ),
    (
        ("agent", "autonomous", "workflow", "tool use", "mcp"),
        [("AI Agents", "claude"), ("Workflows", "weave")],
    ),
    (
        ("photoshop", "design", "ui", "ux", "software", "code", "craft"),
        [("Software", "comfy"), ("AI Craft", "weave")],
    ),
    (
        ("future", "history", "work", "jobs", "society", "economy"),
        [("Future of Work", "replit"), ("AI Shift", "claude")],
    ),
]


def normalize_url(url: str) -> str:
    """Normalize a Substack post URL for deduplication across minor variations."""
    parsed = urllib.parse.urlsplit(url.strip())
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, netloc, path, "", ""))


def clean_html_text(raw: str) -> str:
    """Strip HTML tags, decode entities, and collapse whitespace."""
    if not raw:
        return ""
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", raw, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def extract_excerpt_paragraphs(content_html: str, max_chars: int = 380) -> list[str]:
    """Extract readable body paragraphs from content:encoded for fallback card rendering."""
    if not content_html:
        return []
    paras: list[str] = []
    for match in re.finditer(r"<p\b[^>]*>(.*?)</p>", content_html, flags=re.I | re.S):
        txt = clean_html_text(match.group(1))
        if txt and len(txt) > 20:
            paras.append(txt)
        if sum(len(p) for p in paras) >= max_chars:
            break
    if not paras:
        plain = clean_html_text(content_html)
        if plain:
            paras.append(plain[:max_chars])
    return paras[:3]


def parse_pub_date(raw_date: str) -> datetime:
    """Parse RFC 2822 or ISO publication timestamp to timezone-aware UTC datetime."""
    if raw_date:
        try:
            dt = email.utils.parsedate_to_datetime(raw_date.strip())
            if dt is not None:
                return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            pass
        try:
            dt = datetime.fromisoformat(raw_date.strip().replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def format_short_date(dt: datetime) -> str:
    """Format a date like 'Nov 6' (cross-platform without %-d)."""
    return f"{dt.strftime('%b')} {dt.day}"


def format_card_date(dt: datetime) -> str:
    """Format a date like 'NOV 6, 2026' for typography fallback cards."""
    return f"{dt.strftime('%b').upper()} {dt.day}, {dt.year}"


def slugify_post(url: str, title: str, used_paths: set[str]) -> str:
    """Derive a stable collision-free filename stem under assets/blogs/."""
    path = urllib.parse.urlsplit(url).path.rstrip("/")
    segment = path.split("/")[-1] if path else ""
    slug = re.sub(r"[^a-z0-9]+", "-", segment.lower()).strip("-")
    if not slug:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    slug = (slug or "post")[:64].strip("-")

    candidate = slug
    idx = 2
    while f"assets/blogs/{candidate}.png" in used_paths:
        candidate = f"{slug}-{idx}"
        idx += 1
    return candidate


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Locate a crisp sans/serif TTF across Linux and macOS, falling back cleanly."""
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def wrap_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    max_lines: int,
) -> list[str]:
    """Word-wrap text cleanly into at most max_lines fitting within max_width."""
    words = text.split()
    lines: list[str] = []
    cur = ""
    for word in words:
        trial = f"{cur} {word}".strip() if cur else word
        if draw.textlength(trial, font=font) <= max_width or not cur:
            cur = trial
            continue
        lines.append(cur)
        cur = word
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    elif cur and len(lines) == max_lines:
        # Ellipsize last line if overflowed
        last = lines[-1]
        while last and draw.textlength(last + "...", font=font) > max_width:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = (last + "...") if last else "..."
    return lines


def render_typography_card(
    title: str,
    subtitle: str,
    dt: datetime,
    body_paragraphs: list[str],
    out_path: Path,
) -> None:
    """Render a crisp 1200x750 Substack-style typography card when no cover image exists."""
    img = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    pad_x = 110
    content_w = CARD_WIDTH - pad_x * 2
    y = 66

    title_font = load_font(44, bold=True)
    sub_font = load_font(23, bold=False)
    meta_font = load_font(16, bold=True)
    date_font = load_font(15, bold=False)
    body_font = load_font(22, bold=False)

    # Headline
    for line in wrap_lines(draw, title, title_font, content_w, max_lines=3):
        draw.text((pad_x, y), line, fill=(24, 24, 24), font=title_font)
        y += 54

    # Subtitle
    if subtitle:
        y += 10
        for line in wrap_lines(draw, subtitle, sub_font, content_w, max_lines=2):
            draw.text((pad_x, y), line, fill=(108, 108, 108), font=sub_font)
            y += 32

    # Publication badge + date row
    y += 22
    badge_r = 21
    draw.ellipse(
        (pad_x, y, pad_x + badge_r * 2, y + badge_r * 2),
        fill=(255, 103, 25),
    )
    draw.text((pad_x + 58, y + 2), "TOKEN BY TOKEN", fill=(55, 55, 55), font=meta_font)
    draw.text((pad_x + 58, y + 24), format_card_date(dt), fill=(130, 130, 130), font=date_font)
    y += badge_r * 2 + 18

    # Subtle divider
    draw.line((pad_x, y, CARD_WIDTH - pad_x, y), fill=(232, 232, 232), width=2)
    y += 28

    # Opening body lines
    for para in body_paragraphs:
        if y > CARD_HEIGHT - 64:
            break
        for line in wrap_lines(draw, para, body_font, content_w, max_lines=5):
            if y > CARD_HEIGHT - 56:
                break
            draw.text((pad_x, y), line, fill=(48, 48, 48), font=body_font)
            y += 33
        y += 16

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=True)


def normalize_cover_image(raw_bytes: bytes, out_path: Path) -> bool:
    """Convert an image into a crisp 1200x750 (16:10) PNG; returns False if unusable."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as src:
            w, h = src.size
            if w < 180 or h < 120:
                return False
            img = src.convert("RGBA") if src.mode in ("P", "LA", "RGBA") else src.convert("RGB")
            if img.mode == "RGBA":
                bg = Image.new("RGB", img.size, (250, 249, 246))
                bg.paste(img, mask=img.split()[3])
                img = bg

            ratio = w / float(h)
            if ratio >= 0.78:
                result = ImageOps.fit(
                    img,
                    (CARD_WIDTH, CARD_HEIGHT),
                    method=Image.Resampling.LANCZOS,
                    centering=(0.5, 0.38),
                )
            else:
                contained = ImageOps.contain(
                    img,
                    (CARD_WIDTH - 80, CARD_HEIGHT - 40),
                    method=Image.Resampling.LANCZOS,
                )
                result = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), (250, 249, 246))
                ox = (CARD_WIDTH - contained.width) // 2
                oy = (CARD_HEIGHT - contained.height) // 2
                result.paste(contained, (ox, oy))

            out_path.parent.mkdir(parents=True, exist_ok=True)
            result.save(out_path, format="PNG", optimize=True)
            return True
    except Exception:
        return False


def _build_ssl_context() -> ssl.SSLContext:
    """Create a strict TLS context using certifi or OS CA bundles."""
    try:
        import certifi  # type: ignore

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    for ca_path in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
        if os.path.exists(ca_path):
            return ssl.create_default_context(cafile=ca_path)
    return ssl.create_default_context()


_SSL_CTX = _build_ssl_context()


def fetch_bytes(url: str, accept: Optional[str] = None, timeout: int = 25) -> bytes:
    """Fetch URL bytes with an explicit user-agent and timeout."""
    headers = dict(HTTP_HEADERS)
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
        return resp.read()


def find_candidate_images(item: ET.Element, content_html: str) -> list[str]:
    """Collect candidate cover image URLs from enclosure, media tags, and body HTML."""
    urls: list[str] = []
    for enc in item.findall("enclosure"):
        url = (enc.attrib.get("url") or "").strip()
        typ = (enc.attrib.get("type") or "").lower()
        if url and (not typ or typ.startswith("image/")):
            urls.append(url)
    for tag in ("media:content", "media:thumbnail"):
        for node in item.findall(tag, NS):
            url = (node.attrib.get("url") or "").strip()
            if url:
                urls.append(url)
    if content_html:
        for match in re.finditer(r'<img\b[^>]*\bsrc=["\']([^"\']+)["\']', content_html, flags=re.I):
            src = html.unescape(match.group(1).strip())
            if src and "img/substack.png" not in src and "icon" not in src.lower():
                urls.append(src)
    # Preserve order while deduplicating
    seen: set[str] = set()
    unique: list[str] = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            unique.append(url)
    return unique


def choose_tags(
    title: str,
    subtitle: str,
    categories: list[str],
    dt: datetime,
) -> list[tuple[str, str]]:
    """Build 2 topic pills + short date pill matching existing #blogs styling."""
    tags: list[tuple[str, str]] = []
    cleaned_cats = [c.strip() for c in categories if c.strip() and len(c.strip()) <= 24]
    if cleaned_cats:
        for idx, cat in enumerate(cleaned_cats[:2]):
            tags.append((cat, TAG_COLOR_CLASSES[idx % len(TAG_COLOR_CLASSES)]))
    else:
        haystack = f"{title} {subtitle}".lower()
        for keywords, mapped in TOPIC_RULES:
            if any(k.lower() in haystack for k in keywords):
                tags.extend(mapped)
                break
        if not tags:
            tags.extend([("AI", "claude"), ("Token By Token", "weave")])

    tags.append((format_short_date(dt), "framer"))
    return tags


def parse_existing_cards(block: str) -> tuple[dict[str, str], list[str], set[str]]:
    """Map existing <a class="slide cs" ...> lines by normalized href URL."""
    by_url: dict[str, str] = {}
    ordered_urls: list[str] = []
    used_imgs: set[str] = set()

    for line in block.splitlines():
        stripped = line.strip()
        if not stripped.startswith("<a "):
            continue
        href_m = re.search(r'\bhref="([^"]+)"', stripped)
        img_m = re.search(r'\bsrc="([^"]+)"', stripped)
        if img_m:
            used_imgs.add(img_m.group(1).strip())
        if href_m:
            norm = normalize_url(html.unescape(href_m.group(1)))
            by_url[norm] = stripped
            ordered_urls.append(norm)
    return by_url, ordered_urls, used_imgs


def build_slide_html(
    url: str,
    img_rel: str,
    title: str,
    description: str,
    tags: list[tuple[str, str]],
) -> str:
    """Format a single single-line slide card matching index.html #blogs markup."""
    tags_html = "".join(
        f'<span class="{cls}">{html.escape(label, quote=False)}</span>'
        for label, cls in tags
    )
    return (
        f'<a class="slide cs" href="{html.escape(url, quote=True)}" '
        f'target="_blank" rel="noopener">'
        f'<div class="csm"><img src="{html.escape(img_rel, quote=True)}" '
        f'alt="{html.escape(title, quote=True)}"/></div>'
        f'<p class="t">{html.escape(title, quote=False)}</p>'
        f'<p class="d">{html.escape(description, quote=False)}</p>'
        f'<div class="tags">{tags_html}</div></a>'
    )


def sync_blogs(
    repo_root: Path,
    feed_url: str = DEFAULT_FEED_URL,
    feed_xml_bytes: Optional[bytes] = None,
    dry_run: bool = False,
) -> tuple[bool, list[str]]:
    """Sync RSS feed entries into index.html; returns (changed, newly_added_titles)."""
    index_path = repo_root / "index.html"
    html_text = index_path.read_text(encoding="utf-8")

    start_idx = html_text.find(START_MARKER)
    end_idx = html_text.find(END_MARKER)
    if start_idx == -1 or end_idx == -1 or end_idx <= start_idx:
        raise RuntimeError(f"Could not locate {START_MARKER} ... {END_MARKER} in {index_path}")

    inner_start = start_idx + len(START_MARKER)
    current_block = html_text[inner_start:end_idx]
    existing_by_url, existing_order, used_imgs = parse_existing_cards(current_block)

    if feed_xml_bytes is None:
        feed_xml_bytes = fetch_bytes(feed_url)

    root = ET.fromstring(feed_xml_bytes)
    channel = root.find("channel")
    items = channel.findall("item") if channel is not None else root.findall(".//item")

    parsed_entries: list[tuple[datetime, str, str]] = []
    seen_feed_urls: set[str] = set()
    added_titles: list[str] = []

    for item in items:
        raw_link = (item.findtext("link") or item.findtext("guid") or "").strip()
        if not raw_link:
            continue
        norm_link = normalize_url(raw_link)
        if norm_link in seen_feed_urls:
            continue
        seen_feed_urls.add(norm_link)

        dt = parse_pub_date(item.findtext("pubDate") or "")
        if norm_link in existing_by_url:
            parsed_entries.append((dt, norm_link, existing_by_url[norm_link]))
            continue

        title = clean_html_text(item.findtext("title") or "") or "Untitled Post"
        desc = clean_html_text(item.findtext("description") or "")
        content_node = item.find("content:encoded", NS)
        content_html = content_node.text if content_node is not None and content_node.text else ""
        paragraphs = extract_excerpt_paragraphs(content_html)
        if not desc and paragraphs:
            desc = paragraphs[0]
        if len(desc) > 150:
            desc = desc[:147].rsplit(" ", 1)[0].rstrip(".,;:") + "..."

        slug = slugify_post(raw_link, title, used_imgs)
        img_rel = f"assets/blogs/{slug}.png"
        img_path = repo_root / img_rel
        used_imgs.add(img_rel)

        if not dry_run:
            saved = False
            for cand_url in find_candidate_images(item, content_html):
                try:
                    raw_img = fetch_bytes(cand_url, accept="image/png, image/jpeg, image/webp, */*")
                    if normalize_cover_image(raw_img, img_path):
                        saved = True
                        break
                except Exception:
                    continue
            if not saved:
                render_typography_card(title, desc, dt, paragraphs, img_path)

        categories = [clean_html_text(c.text or "") for c in item.findall("category")]
        tags = choose_tags(title, desc, categories, dt)
        card_html = build_slide_html(raw_link, img_rel, title, desc, tags)
        parsed_entries.append((dt, norm_link, card_html))
        added_titles.append(title)

    if not added_titles:
        return False, []

    # Order newly synced/feed entries newest-first, then preserve any older cards not in feed
    parsed_entries.sort(key=lambda row: row[0], reverse=True)
    ordered_cards = [row[2] for row in parsed_entries]
    for old_url in existing_order:
        if old_url not in seen_feed_urls:
            ordered_cards.append(existing_by_url[old_url])

    indent = "      "
    new_block = "\n" + "\n".join(f"{indent}{card}" for card in ordered_cards) + "\n      "
    updated_html = html_text[:inner_start] + new_block + html_text[end_idx:]

    if updated_html == html_text:
        return False, []

    if not dry_run:
        index_path.write_text(updated_html, encoding="utf-8")

    return True, added_titles


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed-url", default=DEFAULT_FEED_URL, help="Substack RSS feed URL")
    parser.add_argument("--feed-file", type=Path, help="Optional local XML file instead of HTTP fetch")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--dry-run", action="store_true", help="Do not write images or index.html")
    args = parser.parse_args(argv)

    xml_bytes = args.feed_file.read_bytes() if args.feed_file else None
    changed, added = sync_blogs(
        repo_root=args.repo_root,
        feed_url=args.feed_url,
        feed_xml_bytes=xml_bytes,
        dry_run=args.dry_run,
    )
    if changed:
        print(f"Synced {len(added)} new blog post(s): " + ", ".join(added))
    else:
        print("Already up to date; no new Substack posts found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
