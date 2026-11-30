"""Camoufox scrape microservice.

Implements the same /scrape contract as Firecrawl's playwright-service, so
Firecrawl can use Camoufox (anti-detect Firefox) as its browser rendering
engine. Request: {url, wait_after_load, timeout, headers, check_selector}.
Response: {content, pageStatusCode, contentType?, pageError?}.

Also exposes /screenshot (called directly by the gateway, not through
Firecrawl, whose playwright-service contract cannot carry images):
{url, wait_after_load, timeout, full_page} -> {screenshot: base64 PNG,
pageStatusCode, title}.
"""

import asyncio
import base64
import logging
import os
import socket
import time
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from camoufox.async_api import AsyncCamoufox
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from pydantic import BaseModel, Field

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
)
logger = logging.getLogger("camoufox")

HEADLESS_MODE = os.environ.get("CAMOUFOX_HEADLESS", "virtual")  # 'virtual' uses Xvfb (stealthier)
MAX_CONCURRENT_PAGES = int(os.environ.get("MAX_CONCURRENT_PAGES", "5"))

# Navigation budget for requests that arrive without one. Firecrawl's playwright
# engine sends `timeout: scrapeTimeout()` — the scrape's *remaining* budget — and
# drops the key entirely when the caller set no scrape timeout, so this is local
# policy, not a mirror of a Firecrawl constant: callers that do send a timeout are
# always honored verbatim. Two knobs because the endpoints buy different things:
# /screenshot pays for a full-page capture on top of the navigation.
NAV_TIMEOUT_MS = int(os.environ.get("CAMOUFOX_NAV_TIMEOUT_MS", "30000"))
CAPTURE_TIMEOUT_MS = int(os.environ.get("CAMOUFOX_CAPTURE_TIMEOUT_MS", "60000"))


def nav_timeout(requested: int | None, fallback: int) -> tuple[int, str]:
    """Effective navigation timeout: the caller's, else `fallback`.

    Zero is Playwright's "never time out", and a negative or tiny remainder is
    what scrapeTimeout() yields for a scrape already at its deadline; neither is a
    usable budget, and honoring one would strand a page (and its semaphore slot)
    with no bound. Fall back instead of failing the request outright.
    """
    if requested is None:
        return fallback, "default"
    if requested <= 0:
        return fallback, f"default (caller sent {requested}ms)"
    return requested, "caller"


camoufox_cm = None
browser = None
semaphore = asyncio.Semaphore(MAX_CONCURRENT_PAGES)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global camoufox_cm, browser
    headless = True if HEADLESS_MODE == "true" else HEADLESS_MODE
    camoufox_cm = AsyncCamoufox(headless=headless)
    browser = await camoufox_cm.__aenter__()
    yield
    await camoufox_cm.__aexit__(None, None, None)


app = FastAPI(title="camoufox-service", lifespan=lifespan)


class ScreenshotRequest(BaseModel):
    url: str
    wait_after_load: int = Field(1000, description="ms to let the page settle before capture")
    timeout: int | None = Field(
        None, description="navigation timeout in ms; local default when omitted"
    )
    full_page: bool = Field(True, description="capture the entire page, not just the viewport")


class ScrapeRequest(BaseModel):
    url: str
    wait_after_load: int = Field(0, description="ms to wait after load")
    # Caller-supplied budget wins; see nav_timeout for what happens when the key
    # is absent (Firecrawl omits it) or unusable.
    timeout: int | None = Field(
        None, description="navigation timeout in ms; local default when omitted"
    )
    headers: dict[str, str] | None = None
    check_selector: str | None = None
    skip_tls_verification: bool = False  # accepted for contract parity; TLS handled at launch


async def resolver_note(url: str) -> str:
    """Time a system-resolver lookup for `url`'s host.

    Logged when a navigation dies in about:blank, where the call log can't tell
    a slow browser from a dead network: a fast lookup here next to a timed-out
    goto points at the browser's side (connect/TLS/browser), not at DNS or the
    site. getaddrinfo is the system resolver (/etc/resolv.conf), the same path
    curl takes.
    """
    host = urlparse(url).hostname
    if not host:
        return "no host to resolve"
    t0 = time.monotonic()
    try:
        await asyncio.wait_for(asyncio.to_thread(socket.getaddrinfo, host, None), 5)
        return f"system resolver answered {host} in {time.monotonic() - t0:.2f}s"
    except Exception as e:
        return (
            f"system resolver failed for {host} after {time.monotonic() - t0:.2f}s: "
            f"{type(e).__name__}: {e}"
        )


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "browser": browser is not None,
        "headless": HEADLESS_MODE,
        "nav_timeout_ms": NAV_TIMEOUT_MS,
        "capture_timeout_ms": CAPTURE_TIMEOUT_MS,
    }


@app.post("/screenshot")
async def screenshot(req: ScreenshotRequest):
    async with semaphore:
        page = None
        t0 = time.monotonic()
        timeout, timeout_src = nav_timeout(req.timeout, CAPTURE_TIMEOUT_MS)
        logger.info(
            "screenshot start url=%s full_page=%s timeout=%dms (%s)",
            req.url, req.full_page, timeout, timeout_src,
        )
        try:
            page = await browser.new_page()
            # domcontentloaded, not load: the load event can hang past the
            # timeout on tracker/ad requests, and a settle delay after DOM
            # ready is enough for a visual capture.
            response = None
            try:
                response = await page.goto(
                    req.url, wait_until="domcontentloaded", timeout=timeout
                )
            except PlaywrightTimeoutError:
                # about:blank means navigation never committed — a real failure.
                # Otherwise the event just never fired (hung trackers, slow
                # subresources); capture whatever has rendered.
                if page.url == "about:blank":
                    logger.error(
                        "screenshot goto timed out in about:blank url=%s; %s",
                        req.url,
                        await resolver_note(req.url),
                    )
                    raise
                logger.warning(
                    "screenshot goto timed out after %dms but DOM committed url=%s; capturing anyway",
                    timeout, req.url,
                )
            if req.wait_after_load > 0:
                await page.wait_for_timeout(req.wait_after_load)
            degraded = False
            try:
                # Explicit timeout: page.screenshot defaults to 30s internally,
                # which full-page captures of very tall pages can exceed even
                # when the caller allowed a longer overall budget.
                img = await page.screenshot(
                    full_page=req.full_page, type="png", timeout=timeout
                )
            except Exception as cap_err:
                if not req.full_page:
                    raise
                # Full-page capture fails on very tall/heavy pages (Firefox
                # surface-size limits, capture timeout under memory pressure).
                # A viewport shot is better than a 500.
                logger.warning(
                    "full-page capture failed url=%s (%s: %s); retrying viewport-only",
                    req.url, type(cap_err).__name__, cap_err,
                )
                # Viewport capture is cheap — if the page is so wedged that even
                # this times out, fail fast instead of burning another full budget.
                img = await page.screenshot(
                    full_page=False, type="png", timeout=min(timeout, 15000)
                )
                degraded = True
            body = {
                "screenshot": base64.b64encode(img).decode(),
                "pageStatusCode": response.status if response else 200,
                "title": await page.title(),
            }
            if degraded:
                body["degraded"] = "full-page capture failed; captured viewport only"
            logger.info(
                "screenshot ok url=%s bytes=%d elapsed=%.1fs%s",
                req.url, len(img), time.monotonic() - t0,
                " (viewport fallback)" if degraded else "",
            )
            return JSONResponse(body)
        except Exception as e:
            logger.exception(
                "screenshot failed url=%s elapsed=%.1fs", req.url, time.monotonic() - t0
            )
            return JSONResponse(
                status_code=500,
                content={"error": f"Screenshot failed: {type(e).__name__}: {e}"},
            )
        finally:
            if page:
                try:
                    await page.close()
                except Exception:
                    pass


@app.post("/scrape")
async def scrape(req: ScrapeRequest):
    async with semaphore:
        page = None
        t0 = time.monotonic()
        timeout, timeout_src = nav_timeout(req.timeout, NAV_TIMEOUT_MS)
        logger.info(
            "scrape start url=%s timeout=%dms (%s)", req.url, timeout, timeout_src
        )
        try:
            page = await browser.new_page()

            if req.headers:
                # Drop user-agent/cookie-alikes that would clash with Camoufox's
                # generated fingerprint; forward the rest.
                filtered = {
                    k: v for k, v in req.headers.items() if k.lower() != "user-agent"
                }
                if filtered:
                    await page.set_extra_http_headers(filtered)

            # Wait for the initial document, not every dependent resource.
            # The "load" event can be delayed indefinitely by trackers, ads, or
            # other long-lived subresources.
            response = None
            try:
                response = await page.goto(
                    req.url,
                    wait_until="domcontentloaded",
                    timeout=timeout,
                )
            except PlaywrightTimeoutError:
                # If navigation committed, the page may still contain useful
                # content even though DOMContentLoaded did not fire in time.
                # about:blank indicates that navigation never left the initial
                # page, so preserve the original failure in that case.
                if page.url == "about:blank":
                    logger.error(
                        "scrape goto timed out in about:blank url=%s; %s",
                        req.url,
                        await resolver_note(req.url),
                    )
                    raise
                logger.warning(
                    "scrape goto timed out after %dms but navigation committed "
                    "url=%s; extracting available content",
                    timeout,
                    req.url,
                )

            if req.wait_after_load > 0:
                await page.wait_for_timeout(req.wait_after_load)

            if req.check_selector:
                await page.wait_for_selector(req.check_selector, timeout=timeout)

            content = await page.content()
            status = response.status if response else 200
            content_type = (response.headers.get("content-type") if response else None) or ""

            body = {
                "content": content,
                "pageStatusCode": status,
                "contentType": content_type,
            }
            if status != 200:
                body["pageError"] = f"HTTP {status}"
            logger.info(
                "scrape ok url=%s status=%d bytes=%d elapsed=%.1fs",
                req.url, status, len(content), time.monotonic() - t0,
            )
            return JSONResponse(body)
        except Exception as e:
            logger.exception(
                "scrape failed url=%s elapsed=%.1fs", req.url, time.monotonic() - t0
            )
            return JSONResponse(
                status_code=500,
                content={"error": f"An error occurred while fetching the page: {type(e).__name__}: {e}"},
            )
        finally:
            if page:
                try:
                    await page.close()
                except Exception:
                    pass
