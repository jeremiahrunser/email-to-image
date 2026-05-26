"""
main.py
FastAPI app: upload an .eml, get back an image.

Run locally:
    pip install -r requirements.txt
    playwright install chromium
    uvicorn main:app --reload

Optional token auth:
    Set env var APP_TOKEN to require a token on the /convert endpoint.
    Frontend prompts for it and stores it in localStorage.
"""
from __future__ import annotations

import os
import re
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from playwright.async_api import async_playwright

from render_core import parse_eml, render_gif, render_static, wrap_html


APP_TOKEN = os.environ.get("APP_TOKEN", "").strip()
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_FORMATS = {"png", "jpg", "jpeg", "gif"}

_browser_state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    pw = await async_playwright().start()
    browser = await pw.chromium.launch()
    _browser_state["pw"] = pw
    _browser_state["browser"] = browser
    print(f"Browser ready. Auth: {'token required' if APP_TOKEN else 'PUBLIC (no token)'}")
    yield
    await browser.close()
    await pw.stop()


app = FastAPI(title="Email to Image", lifespan=lifespan)


def _check_token(authorization: Optional[str], x_app_token: Optional[str]) -> None:
    if not APP_TOKEN:
        return
    if x_app_token and x_app_token == APP_TOKEN:
        return
    if authorization and authorization == f"Bearer {APP_TOKEN}":
        return
    raise HTTPException(status_code=401, detail="Invalid or missing token")


def _safe_filename(subject: str, fmt: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (subject or "email").lower()).strip("-")[:50]
    return f"{base or 'email'}.{fmt}"


@app.get("/healthz")
async def health():
    return {"ok": True, "auth": bool(APP_TOKEN)}


@app.get("/api/config")
async def config():
    """Tells the frontend whether a token is required."""
    return {"auth_required": bool(APP_TOKEN)}


@app.post("/api/convert")
async def convert(
    file: UploadFile = File(...),
    format: str = Form("png"),
    width: int = Form(600),
    scale: int = Form(2),
    quality: int = Form(90),
    gif_duration: float = Form(5.0),
    gif_fps: int = Form(10),
    authorization: Optional[str] = Header(default=None),
    x_app_token: Optional[str] = Header(default=None, alias="X-App-Token"),
):
    _check_token(authorization, x_app_token)

    fmt = format.lower()
    if fmt == "jpeg":
        fmt = "jpg"
    if fmt not in ALLOWED_FORMATS:
        raise HTTPException(400, f"format must be one of {sorted(ALLOWED_FORMATS)}")

    if not (file.filename or "").lower().endswith(".eml"):
        raise HTTPException(400, "Upload must be a .eml file")

    # Bound parameters defensively
    width = max(200, min(2000, int(width)))
    scale = max(1, min(3, int(scale)))
    quality = max(40, min(100, int(quality)))
    gif_duration = max(0.5, min(30.0, float(gif_duration)))
    gif_fps = max(2, min(20, int(gif_fps)))

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 10 MB)")
    if len(content) == 0:
        raise HTTPException(400, "Empty file")

    eml_path = Path(tempfile.NamedTemporaryFile(suffix=".eml", delete=False).name)
    out_path = Path(tempfile.NamedTemporaryFile(suffix=f".{fmt}", delete=False).name)
    try:
        eml_path.write_bytes(content)
        try:
            html, meta = parse_eml(eml_path)
        except ValueError as e:
            raise HTTPException(400, str(e))

        html = wrap_html(html)
        browser = _browser_state["browser"]

        if fmt == "gif":
            await render_gif(
                browser, html, out_path,
                width=width, duration=gif_duration, fps=gif_fps, scale=1,
            )
            media_type = "image/gif"
        elif fmt in ("jpg", "jpeg"):
            await render_static(
                browser, html, out_path,
                width=width, fmt="jpg", quality=quality, scale=scale,
            )
            media_type = "image/jpeg"
        else:
            await render_static(
                browser, html, out_path,
                width=width, fmt="png", quality=quality, scale=scale,
            )
            media_type = "image/png"

        image_data = out_path.read_bytes()
        filename = _safe_filename(meta.get("subject", ""), fmt)
        return Response(
            content=image_data,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Email-Subject": meta.get("subject", "")[:200].encode("ascii", "ignore").decode(),
            },
        )
    finally:
        eml_path.unlink(missing_ok=True)
        out_path.unlink(missing_ok=True)


# Serve static frontend at /
app.mount("/", StaticFiles(directory="static", html=True), name="static")
