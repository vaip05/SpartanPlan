"""Add approved classes to a student's own one.SJSU cart.

The student logs in. This module never types a password, never solves a
CAPTCHA or two-factor prompt, and never clicks Finish Enrolling.
"""

import logging
import time
from urllib.parse import urlparse

from spartanplan.config import DATA_DIR

log = logging.getLogger("spartanplan.browser")

FORBIDDEN = (
    "finish enrolling",
    "finish enrollment",
    "submit enrollment",
    "confirm enrollment",
    "complete enrollment",
    "enroll",
    "drop",
    "swap",
    "delete",
    "payment",
)

_PLAYWRIGHT = None
_CONTEXT = None


def button_allowed(label: str) -> bool:
    text = " ".join((label or "").lower().split())
    if not text or any(bad in text for bad in FORBIDDEN):
        return False
    has_add = "add" in text
    has_cart = "cart" in text
    return has_add and has_cart


def assert_click_allowed(label: str) -> None:
    if not button_allowed(label):
        raise RuntimeError(f"Refusing to click {label!r}.")


def host_ok(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "sjsu.edu" or host.endswith(".sjsu.edu")


def page_matches_cart(text: str) -> bool:
    body = (text or "").lower()
    return "shopping cart" in body or ("class nbr" in body and "add" in body)


def looks_like_finish_page(text: str) -> bool:
    body = (text or "").lower()
    return "finish enrolling" in body and ("confirm" in body or "submit" in body)


def decide_action(body_text: str, buttons: list[str], class_number: str, already: list[str]) -> dict:
    if str(class_number) in already:
        return {"action": "skip", "reason": f"{class_number} is already in the cart."}
    if looks_like_finish_page(body_text):
        return {"action": "stop", "reason": "Stopped on the final enrollment page. Finish Enrolling was not clicked."}
    if not page_matches_cart(body_text):
        return {"action": "stop", "reason": "The page is not the one.SJSU enrollment shopping cart."}
    allowed = [label for label in buttons if button_allowed(label)]
    if not allowed:
        return {"action": "stop", "reason": "No Add to Cart control was found, so nothing was clicked."}
    return {"action": "add", "button": allowed[0], "class_number": str(class_number)}


def _stopped(message: str, added: list[dict], payload: dict) -> dict:
    return {
        "ok": False,
        "error": message,
        "status": "not_changed" if not added else "partial_cart",
        "enrolled": False,
        "finish_enrolling_clicked": False,
        "classes": added,
        "count": len(added),
        "student_name": payload.get("student_name"),
        "term": payload.get("term"),
        "mode": "browser",
        "system": "one.SJSU",
        "message": message,
        "stopped_before": "Finish Enrolling",
        "confidence": 1,
    }


def _button_labels(page) -> list[str]:
    labels = []
    locator = page.locator("button, a, input[type='button'], input[type='submit']")
    count = min(locator.count(), 80)
    for index in range(count):
        item = locator.nth(index)
        try:
            text = item.inner_text(timeout=500) if item.evaluate("el => el.tagName") != "INPUT" else item.get_attribute("value")
        except Exception:
            text = ""
        if text and text.strip():
            labels.append(" ".join(text.split()))
    return labels


def _class_field(page):
    selectors = [
        "input[id*='CLASS_NBR']",
        "input[id*='class_nbr']",
        "input[name*='CLASS_NBR']",
        "input[title*='Class Nbr' i]",
        "input[aria-label*='Class Number' i]",
        "input[aria-label*='Class Nbr' i]",
    ]
    for selector in selectors:
        field = page.locator(selector)
        if field.count():
            element = field.first
            if (element.get_attribute("type") or "").lower() == "password":
                continue
            return element
    return None


def _click_label(page, label: str) -> None:
    assert_click_allowed(label)
    locator = page.locator("button, a, input[type='button'], input[type='submit']")
    count = min(locator.count(), 80)
    for index in range(count):
        item = locator.nth(index)
        try:
            tag = item.evaluate("el => el.tagName")
            text = item.get_attribute("value") if tag == "INPUT" else item.inner_text(timeout=500)
        except Exception:
            continue
        text = " ".join((text or "").split())
        if text == label:
            assert_click_allowed(text)
            item.click()
            return
    raise RuntimeError(f"The Add to Cart control {label!r} disappeared before it could be used.")


def add_to_cart(payload: dict, meetings: list[dict]) -> dict:
    """Open one.SJSU and add the approved class numbers. Leaves the browser open."""
    global _PLAYWRIGHT, _CONTEXT
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        return _stopped(
            f"Browser mode needs Playwright ({exc}). Nothing was clicked. Install it with "
            "'pip install playwright' and 'playwright install chromium', or use mock mode.",
            [],
            payload,
        )

    profile = DATA_DIR / "browser-profile"
    profile.mkdir(parents=True, exist_ok=True)
    playwright = sync_playwright().start()
    _PLAYWRIGHT = playwright
    context = playwright.chromium.launch_persistent_context(
        str(profile),
        headless=False,
        viewport={"width": 1280, "height": 900},
    )
    _CONTEXT = context
    page = context.pages[0] if context.pages else context.new_page()
    page.goto("https://one.sjsu.edu/", wait_until="domcontentloaded")
    deadline = time.time() + 180
    ready = False
    while time.time() < deadline:
        try:
            body = page.inner_text("body")
        except Exception:
            body = ""
        if host_ok(page.url) and page_matches_cart(body):
            ready = True
            break
        page.wait_for_timeout(1000)
    if not ready:
        return _stopped(
            "Stopped. Log in yourself and open the enrollment shopping cart. "
            "SpartanPlan does not type your password or complete two-factor prompts.",
            [],
            payload,
        )

    added = []
    for meeting in meetings:
        class_number = str(meeting["class_number"])
        if not host_ok(page.url):
            return _stopped("Stopped because the page left sjsu.edu before the class was added.", added, payload)
        try:
            body = page.inner_text("body")
        except Exception:
            body = ""
        decision = decide_action(body, _button_labels(page), class_number, [row["class_number"] for row in added])
        if decision["action"] == "stop":
            return _stopped(decision["reason"], added, payload)
        if decision["action"] == "skip":
            added.append(meeting)
            continue
        field = _class_field(page)
        if field is None:
            return _stopped(f"Could not find the class number field for {class_number}. Stopped.", added, payload)
        field.fill("")
        field.fill(class_number)
        try:
            _click_label(page, decision["button"])
        except Exception as exc:
            log.warning("Cart click stopped: %s", exc)
            return _stopped(str(exc), added, payload)
        page.wait_for_timeout(1500)
        body = page.inner_text("body")
        if looks_like_finish_page(body):
            return _stopped(
                "Stopped on the final enrollment confirmation. Finish Enrolling was not clicked.",
                added,
                payload,
            )
        if class_number not in body:
            return _stopped(f"Class {class_number} did not appear in the cart. Stopped.", added, payload)
        added.append(meeting)

    count = len(added)
    return {
        "ok": True,
        "status": "in_shopping_cart",
        "enrolled": False,
        "finish_enrolling_clicked": False,
        "classes": added,
        "count": count,
        "class_numbers": [row["class_number"] for row in added],
        "student_name": payload.get("student_name"),
        "term": payload.get("term"),
        "mode": "browser",
        "system": "one.SJSU shopping cart",
        "message": f"EnrollmentCartAgent added {count} approved classes to the shopping cart.",
        "stopped_before": "Finish Enrolling",
        "confidence": 0.9,
        "source": "Authenticated one.SJSU session. The browser was left open so you can review the cart.",
    }
