from __future__ import annotations

from datetime import datetime

from playwright.async_api import BrowserContext
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from .models import MonitorTarget, Snapshot
from .tixcraft_parser import parse_tixcraft_page


def _redirected_to_activity(original_url: str, final_url: str) -> bool:
    original = original_url.lower()
    final = final_url.lower()

    if "/ticket/area/" not in original:
        return False

    if "/ticket/area/" in final:
        return False

    return "/activity" in final


async def fetch_snapshot(
    context: BrowserContext,
    target: MonitorTarget,
    navigation_timeout_ms: int,
    extra_wait_ms: int,
) -> Snapshot:
    page = await context.new_page()
    status_code: int | None = None
    html = ""
    final_url = target.url

    try:
        response = await page.goto(
            target.url,
            wait_until="domcontentloaded",
            timeout=navigation_timeout_ms,
        )
        if response is not None:
            status_code = response.status

        await page.wait_for_timeout(max(1200, extra_wait_ms))
        html = await page.content()
        final_url = page.url

        # Tixcraft can show an identify/challenge page first and auto-resolve in a few seconds.
        settle_budget_ms = max(8000, extra_wait_ms * 4)
        elapsed_ms = 0
        step_ms = 1200

        probe = parse_tixcraft_page(html=html, status_code=None)
        while probe.blocked and elapsed_ms < settle_budget_ms:
            await page.wait_for_timeout(step_ms)
            elapsed_ms += step_ms
            html = await page.content()
            final_url = page.url
            probe = parse_tixcraft_page(html=html, status_code=None)

        if _redirected_to_activity(target.url, final_url):
            return Snapshot(
                target_id=target.id,
                target_name=target.name,
                target_url=target.url,
                fetched_at=datetime.now().isoformat(timespec="seconds"),
                session_datetime=None,
                session_name=None,
                offers=[],
                blocked=True,
                blocked_reason=(
                    "目標網址被導向 activity 頁面，可能是場次代碼失效或該場次已下架"
                ),
                status_code=status_code,
                final_url=final_url,
            )

    except PlaywrightTimeoutError:
        return Snapshot(
            target_id=target.id,
            target_name=target.name,
            target_url=target.url,
            fetched_at=datetime.now().isoformat(timespec="seconds"),
            session_datetime=None,
            session_name=None,
            offers=[],
            blocked=True,
            blocked_reason="頁面載入逾時，暫時視為高風險頻率",
            status_code=429,
            final_url=final_url,
        )
    except PlaywrightError as exc:
        return Snapshot(
            target_id=target.id,
            target_name=target.name,
            target_url=target.url,
            fetched_at=datetime.now().isoformat(timespec="seconds"),
            session_datetime=None,
            session_name=None,
            offers=[],
            blocked=True,
            blocked_reason=f"瀏覽器請求失敗: {str(exc).splitlines()[0][:160]}",
            status_code=status_code,
            final_url=final_url,
        )
    finally:
        await page.close()

    # Ignore transient HTTP status here; rely on the settled page content.
    parsed = parse_tixcraft_page(html=html, status_code=None)

    return Snapshot(
        target_id=target.id,
        target_name=target.name,
        target_url=target.url,
        fetched_at=datetime.now().isoformat(timespec="seconds"),
        session_datetime=parsed.session_datetime,
        session_name=parsed.session_name,
        offers=parsed.offers,
        blocked=parsed.blocked,
        blocked_reason=parsed.blocked_reason,
        status_code=status_code,
        final_url=final_url,
    )
