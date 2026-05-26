"""
render_core.py
Shared rendering logic. Imported by both the CLI script and the FastAPI app.
"""
from __future__ import annotations

import base64
import io
import re
import tempfile
from email import policy
from email.parser import BytesParser
from pathlib import Path

from PIL import Image


# ---------------------------------------------------------------------------
# .eml parsing
# ---------------------------------------------------------------------------

def parse_eml(eml_path: Path) -> tuple[str, dict]:
    """Parse an .eml file. Returns (html_with_inline_images_resolved, metadata)."""
    with open(eml_path, "rb") as f:
        msg = BytesParser(policy=policy.default).parse(f)

    html_body: str | None = None
    text_body: str | None = None
    inline_images: dict[str, str] = {}

    def collect(part):
        nonlocal html_body, text_body
        ctype = part.get_content_type()
        if ctype == "text/html" and html_body is None:
            html_body = _safe_get_content(part)
        elif ctype == "text/plain" and text_body is None:
            text_body = _safe_get_content(part)

        cid = part.get("Content-ID")
        if cid and ctype.startswith("image/"):
            cid_clean = cid.strip().strip("<>").strip()
            payload = part.get_payload(decode=True)
            if payload:
                b64 = base64.b64encode(payload).decode("ascii")
                inline_images[cid_clean] = f"data:{ctype};base64,{b64}"

    if msg.is_multipart():
        for part in msg.walk():
            if not part.is_multipart():
                collect(part)
    else:
        collect(msg)

    if html_body is None and text_body is not None:
        from html import escape
        html_body = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<style>body{font:14px/1.5 -apple-system,Segoe UI,sans-serif;"
            "padding:24px;white-space:pre-wrap;color:#1a1a1a;}</style>"
            f"</head><body>{escape(text_body)}</body></html>"
        )

    if html_body is None:
        raise ValueError(f"No HTML or text body found in {eml_path}")

    if inline_images:
        def replace_cid(match: re.Match) -> str:
            cid = match.group(1)
            return inline_images.get(cid, match.group(0))
        html_body = re.sub(
            r"cid:([^\"'>\s)]+)", replace_cid, html_body, flags=re.IGNORECASE
        )

    metadata = {
        "subject": str(msg.get("Subject", "")),
        "from": str(msg.get("From", "")),
        "to": str(msg.get("To", "")),
        "date": str(msg.get("Date", "")),
    }
    return html_body, metadata


def _safe_get_content(part) -> str:
    try:
        return part.get_content()
    except Exception:
        payload = part.get_payload(decode=True)
        if payload is None:
            return ""
        charset = part.get_content_charset() or "utf-8"
        try:
            return payload.decode(charset, errors="replace")
        except LookupError:
            return payload.decode("utf-8", errors="replace")


def wrap_html(html: str) -> str:
    """Ensure the body is wrapped in a valid HTML document."""
    if not re.search(r"<html[\s>]", html, re.IGNORECASE):
        html = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'></head>"
            f"<body>{html}</body></html>"
        )
    return html


# ---------------------------------------------------------------------------
# Rendering (requires a Playwright browser instance passed in)
# ---------------------------------------------------------------------------

async def _open_page(browser, html: str, width: int, scale: int):
    context = await browser.new_context(
        viewport={"width": width, "height": 800},
        device_scale_factor=scale,
    )
    page = await context.new_page()

    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".html", delete=False, encoding="utf-8"
    )
    try:
        tmp.write(html)
        tmp.close()
        await page.goto(
            f"file://{tmp.name}", wait_until="networkidle", timeout=30000
        )
        await page.wait_for_timeout(500)
        return context, page, tmp.name
    except Exception:
        await context.close()
        Path(tmp.name).unlink(missing_ok=True)
        raise


async def render_static(browser, html: str, output_path: Path, width: int,
                        fmt: str, quality: int, scale: int):
    context, page, tmp_path = await _open_page(browser, html, width, scale)
    try:
        kwargs: dict = {"path": str(output_path), "full_page": True}
        if fmt in ("jpg", "jpeg"):
            kwargs["type"] = "jpeg"
            kwargs["quality"] = quality
        else:
            kwargs["type"] = "png"
        await page.screenshot(**kwargs)
    finally:
        await context.close()
        Path(tmp_path).unlink(missing_ok=True)


async def render_gif(browser, html: str, output_path: Path, width: int,
                     duration: float, fps: int, scale: int):
    context, page, tmp_path = await _open_page(browser, html, width, scale)
    try:
        total_frames = max(2, int(round(duration * fps)))
        interval_ms = int(round(1000 / fps))
        frames: list[Image.Image] = []

        for i in range(total_frames):
            png_bytes = await page.screenshot(full_page=True, type="png")
            img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
            frames.append(img)
            if i < total_frames - 1:
                await page.wait_for_timeout(interval_ms)
    finally:
        await context.close()
        Path(tmp_path).unlink(missing_ok=True)

    palettized = [
        f.convert("P", palette=Image.ADAPTIVE, colors=256) for f in frames
    ]
    frame_duration = int(round(1000 / fps))
    palettized[0].save(
        str(output_path),
        save_all=True,
        append_images=palettized[1:],
        duration=frame_duration,
        loop=0,
        optimize=True,
        disposal=2,
    )
