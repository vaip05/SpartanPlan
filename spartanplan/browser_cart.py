"""Add approved classes to a student's own MySJSU / one.SJSU cart.

The student logs in and completes Duo MFA manually. This module never types a
password, never stores credentials or authentication cookies, never solves a
CAPTCHA, and never clicks Finish Enrolling.

Live page clicks stay disabled unless SPARTAN_LIVE_CART=true after university
authorization verifies MySJSU navigation. Unverified selectors must not be
treated as production-ready.
"""

from __future__ import annotations

import logging
import time
from urllib.parse import urlparse

from spartanplan.config import AUTH_WAIT_SECONDS, LIVE_CART_ENABLED, MYSJSU_URL
from spartanplan.execution import finalize_summary, outcome_row, summarize_message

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

# Provisional only. Used when SPARTAN_LIVE_CART=true. Not verified with SJSU.
_PROVISIONAL_CLASS_FIELD_SELECTORS = (
    "input[id*='CLASS_NBR']",
    "input[id*='class_nbr']",
    "input[name*='CLASS_NBR']",
    "input[title*='Class Nbr' i]",
    "input[aria-label*='Class Number' i]",
    "input[aria-label*='Class Nbr' i]",
)

_PLAYWRIGHT = None
_BROWSER = None
_CONTEXT = None


def button_allowed(label: str) -> bool:
    text = " ".join((label or "").lower().split())
    if not text or any(bad in text for bad in FORBIDDEN):
        return False
    has_add = "add" in text
    has_cart = "cart" in text
    return has_add and has_cart


# Steps from the published MySJSU "Add a Class" guide that put a section in the
# shopping cart. Finish Enrolling and Proceed to Step 2 are never included.
_CART_STEPS = {"add classes", "add a class", "add class", "continue", "enter", "next", "ok", "okay", "enroll"}


def cart_step_allowed(label: str) -> bool:
    text = " ".join((label or "").lower().split())
    if not text:
        return False
    if "finish enrolling" in text or "proceed to step" in text or "proceed" in text:
        return False
    if any(bad in text for bad in ("drop", "swap", "delete", "payment", "submit enrollment", "confirm enrollment")):
        return False
    return text in _CART_STEPS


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


def looks_like_auth_page(url: str, text: str = "") -> bool:
    """Heuristic login / Duo gate. Does not claim a verified MySJSU DOM contract."""
    target = f"{url} {(text or '')[:2500]}".lower()
    markers = (
        "duosecurity",
        "duo.com",
        "/login",
        "signin",
        "sign in",
        "log in",
        "password",
        "two-factor",
        "two factor",
        "passcode",
        "authenticate",
        "sso.",
    )
    return any(marker in target for marker in markers)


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


def _base_result(payload: dict, *, ok: bool, status: str, message: str, classes: list[dict], summary: dict, error: str = "") -> dict:
    return {
        "ok": ok,
        "error": error,
        "status": status,
        "enrolled": False,
        "finish_enrolling_clicked": False,
        "classes": classes,
        "count": len(classes),
        "class_numbers": [str(row["class_number"]) for row in classes],
        "student_name": payload.get("student_name"),
        "semester": payload.get("semester") or payload.get("term"),
        "term": payload.get("term"),
        "mode": "browser",
        "system": "one.SJSU / MySJSU",
        "message": message,
        "stopped_before": "Finish Enrolling",
        "confidence": 1 if not ok else 0.9,
        "summary": summary,
        "successful": summary.get("successful") or [],
        "failed": summary.get("failed") or [],
        "skipped": summary.get("skipped") or [],
        "live_automation": bool(payload.get("live_automation") and LIVE_CART_ENABLED),
        "approval_verified": bool(payload.get("approved")),
    }


def _stopped(message: str, added: list[dict], payload: dict, *, failed: list[dict] | None = None, skipped: list[dict] | None = None) -> dict:
    successful = [
        outcome_row(row["class_number"], "successful", "Added to the shopping cart.", row) for row in added
    ]
    failed = list(failed or [])
    skipped = list(skipped or [])
    remaining = {
        str(meeting["class_number"])
        for meeting in payload.get("meetings") or added
    } - {str(row["class_number"]) for row in added} - {
        str(row["class_number"]) for row in failed
    } - {str(row["class_number"]) for row in skipped}
    for number in sorted(remaining):
        meeting = next((row for row in (payload.get("meetings") or []) if str(row["class_number"]) == number), None)
        failed.append(outcome_row(number, "failed", message, meeting))
    summary = finalize_summary(successful, failed, skipped)
    status = "not_changed" if not added else "partial_cart"
    return _base_result(
        payload,
        ok=False,
        status=status,
        message=message,
        classes=added,
        summary=summary,
        error=message,
    )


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
    """Provisional selectors only — gated by LIVE_CART_ENABLED."""
    for selector in _PROVISIONAL_CLASS_FIELD_SELECTORS:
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


def _launch_ephemeral_browser():
    """Headed Google Chrome with an in-memory context. No cookie/profile persistence."""
    global _PLAYWRIGHT, _BROWSER, _CONTEXT
    from playwright.sync_api import sync_playwright

    playwright = sync_playwright().start()
    browser = playwright.chromium.launch(channel="chrome", headless=False)
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    _PLAYWRIGHT = playwright
    _BROWSER = browser
    _CONTEXT = context
    page = context.new_page()
    return page


def _wait_for_authentication(page, payload: dict) -> dict | None:
    """Wait for the student to finish MySJSU login + Duo. Returns a stop result on timeout."""
    deadline = time.time() + AUTH_WAIT_SECONDS
    authenticated = False
    while time.time() < deadline:
        try:
            url = page.url
            body = page.inner_text("body")
        except Exception:
            url = ""
            body = ""
        if host_ok(url) and not looks_like_auth_page(url, body):
            authenticated = True
            break
        page.wait_for_timeout(1000)
    if authenticated:
        return None
    return _stopped(
        "Authentication timed out. Log into MySJSU yourself (including Duo MFA) and try again. "
        "SpartanPlan does not type passwords or store authentication cookies.",
        [],
        payload,
    )


def _guided_without_live_clicks(page, payload: dict, meetings: list[dict]) -> dict:
    """Open MySJSU after login but do not click unverified cart controls."""
    semester = payload.get("semester") or payload.get("term") or "Spring 2027"
    numbers = [str(meeting["class_number"]) for meeting in meetings]
    skipped = [
        outcome_row(
            meeting["class_number"],
            "skipped",
            (
                f"Live MySJSU cart clicks are disabled. After selecting {semester}, "
                f"manually search class {meeting['class_number']} and add only that approved section."
            ),
            meeting,
        )
        for meeting in meetings
    ]
    summary = finalize_summary([], [], skipped)
    message = (
        summarize_message(summary, "browser-guided")
        + f" Browser stayed open at {MYSJSU_URL}. Approved class numbers for {semester}: "
        + ", ".join(numbers)
        + ". Set SPARTAN_LIVE_CART=true only after university authorization verifies navigation."
    )
    try:
        # Leave the student on the portal; do not invent cart navigation clicks.
        page.bring_to_front()
    except Exception:
        pass
    result = _base_result(
        payload,
        ok=True,
        status="awaiting_manual_cart",
        message=message,
        classes=[],
        summary=summary,
    )
    result["confidence"] = 1
    result["source"] = (
        "Authenticated MySJSU browser session opened in headed Google Chrome. "
        "No credentials or cookies were stored. Live Add-to-Cart automation is disabled."
    )
    result["live_automation"] = False
    return result


def _page_text(page) -> str:
    chunks = []
    for frame in page.frames:
        try:
            chunks.append(frame.inner_text("body"))
        except Exception:
            continue
    return "\n".join(chunks)


def _password_visible(page) -> bool:
    for frame in page.frames:
        try:
            if frame.locator("input[type='password']").count():
                return True
        except Exception:
            continue
    return False


def _click_step(page, label: str) -> bool:
    """Click one shopping-cart step. Never clicks Finish Enrolling."""
    wanted = " ".join(label.lower().split())
    if not cart_step_allowed(wanted):
        raise RuntimeError(f"Refusing to click {label!r}.")
    if looks_like_finish_page(_page_text(page)):
        raise RuntimeError("Refusing to click on the final enrollment page. Finish Enrolling was not clicked.")
    if wanted == "enter" and _password_visible(page):
        raise RuntimeError("Refusing to press Enter while a password field is visible.")
    for frame in page.frames:
        try:
            locator = frame.locator("a, button, input[type='button'], input[type='submit']")
            count = min(locator.count(), 80)
        except Exception:
            continue
        for index in range(count):
            item = locator.nth(index)
            try:
                tag = item.evaluate("el => el.tagName")
                text = item.get_attribute("value") if tag == "INPUT" else item.inner_text(timeout=400)
            except Exception:
                continue
            if " ".join((text or "").lower().split()) != wanted:
                continue
            item.click()
            return True
    return False


def _class_field_anywhere(page):
    for frame in page.frames:
        for selector in _PROVISIONAL_CLASS_FIELD_SELECTORS:
            try:
                field = frame.locator(selector)
                if field.count():
                    element = field.first
                    if (element.get_attribute("type") or "").lower() == "password":
                        continue
                    return element
            except Exception:
                continue
    return None


def _term_matches(text: str, term: str) -> bool:
    hay = (text or "").lower()
    words = [word for word in term.lower().replace("-", " ").split() if word]
    return bool(words) and all(word in hay for word in words)


def _choose_add_classes(page) -> bool:
    for frame in page.frames:
        try:
            selects = frame.locator("select")
            count = min(selects.count(), 8)
        except Exception:
            continue
        for index in range(count):
            select = selects.nth(index)
            try:
                labels = select.locator("option").all_inner_texts()
            except Exception:
                continue
            for label in labels:
                if " ".join(label.lower().split()) in {"add classes", "add a class", "add class"}:
                    select.select_option(label=label.strip())
                    go = frame.locator("input[value='Go' i]")
                    if go.count() and not looks_like_finish_page(_page_text(page)):
                        go.first.click()
                    return True
        for name in ("Add Classes", "Add a Class", "Enroll"):
            try:
                link = frame.get_by_role("link", name=name, exact=True)
                if link.count():
                    _click_step(page, name)
                    return True
            except Exception:
                continue
    return False


def _select_term(page, term: str) -> bool:
    for frame in page.frames:
        try:
            radios = frame.locator("input[type='radio']")
            count = min(radios.count(), 15)
        except Exception:
            continue
        for index in range(count):
            radio = radios.nth(index)
            try:
                row_text = radio.evaluate("el => ((el.closest('tr') || el.parentElement || el).innerText || '')")
            except Exception:
                continue
            if not _term_matches(row_text, term):
                continue
            radio.check()
            _click_step(page, "Continue")
            page.wait_for_timeout(1200)
            return True
    return False


def _open_add_classes(page, term: str) -> bool:
    """Reach the class-number box. Stops before any enrollment submission."""
    deadline = time.time() + 25
    term_chosen = False
    while time.time() < deadline:
        if not host_ok(page.url):
            return False
        if _password_visible(page):
            page.wait_for_timeout(500)
            continue
        if _class_field_anywhere(page) is not None:
            if not term_chosen:
                term_chosen = _select_term(page, term) or term_chosen
            if _class_field_anywhere(page) is not None:
                return True
        if _choose_add_classes(page):
            page.wait_for_timeout(1200)
            continue
        if not term_chosen:
            term_chosen = _select_term(page, term)
        page.wait_for_timeout(700)
    return _class_field_anywhere(page) is not None


def _place_one_class(page, class_number: str) -> str:
    """Enter one class number and click Next so it sits in the shopping cart."""
    if not host_ok(page.url):
        return "The page left sjsu.edu before the class was added."
    field = _class_field_anywhere(page)
    if field is None:
        return "The class number field was not on the page."
    field.fill("")
    field.fill(class_number)
    if not _click_step(page, "Enter"):
        return "The Enter button for the class number was not found."
    page.wait_for_timeout(1500)
    if looks_like_finish_page(_page_text(page)):
        return "Stopped on the final enrollment page. Finish Enrolling was not clicked."
    if not _click_step(page, "Next"):
        return "The class review page had no Next button, so it was not placed in the cart."
    page.wait_for_timeout(1500)
    body = _page_text(page)
    if looks_like_finish_page(body):
        return "Stopped on the final enrollment page. Finish Enrolling was not clicked."
    if class_number in body:
        return ""
    return f"Class {class_number} did not appear in the shopping cart."


def _live_add(page, payload: dict, meetings: list[dict]) -> dict:
    """Add approved class numbers to the shopping cart. Never clicks Finish Enrolling."""
    term = payload.get("semester") or payload.get("term") or "Spring 2027"
    if not _open_add_classes(page, term):
        return _stopped(
            "Signed in, but the Add Classes page did not appear. The browser is still open. "
            "Finish Enrolling was not clicked.",
            [],
            payload,
        )

    added = []
    failed = []
    skipped = []
    for meeting in meetings:
        class_number = str(meeting["class_number"])
        if any(str(row["class_number"]) == class_number for row in added):
            skipped.append(outcome_row(class_number, "skipped", f"{class_number} is already in the cart.", meeting))
            continue
        try:
            problem = _place_one_class(page, class_number)
        except Exception as exc:
            log.warning("Cart add stopped: %s", exc)
            problem = str(exc)
        if problem:
            failed.append(outcome_row(class_number, "failed", problem, meeting))
            if "Finish Enrolling" in problem or "left sjsu.edu" in problem:
                break
            continue
        added.append(meeting)

    successful = [outcome_row(row["class_number"], "successful", "Added to the shopping cart.", row) for row in added]
    summary = finalize_summary(successful, failed, skipped)
    status = "in_shopping_cart" if added and not failed else ("partial_cart" if added else "not_changed")
    message = (
        summarize_message(summary, "browser-live")
        + f" Classes were placed in the {term} shopping cart. Finish Enrolling was not clicked."
    )
    result = _base_result(
        payload,
        ok=True,
        status=status,
        message=message,
        classes=added,
        summary=summary,
    )
    result["source"] = (
        "MySJSU Add Classes. Approved class numbers were entered into the shopping cart. "
        "Finish Enrolling was not clicked. Credentials and cookies were not stored."
    )
    result["live_automation"] = True
    return result


def add_to_cart(payload: dict, meetings: list[dict]) -> dict:
    """Open MySJSU in headed Google Chrome after student approval. Leaves the browser open."""
    live = bool(payload.get("live_automation") and LIVE_CART_ENABLED)
    payload = {**payload, "meetings": meetings, "live_automation": live}
    try:
        page = _launch_ephemeral_browser()
    except Exception as exc:
        return _stopped(
            f"Browser mode needs Playwright and installed Google Chrome ({exc}). Nothing was clicked. "
            "Install Playwright with 'pip install playwright', or use mock mode.",
            [],
            payload,
        )

    try:
        page.goto(MYSJSU_URL, wait_until="domcontentloaded")
    except Exception as exc:
        return _stopped(f"Navigation error opening MySJSU: {exc}", [], payload)

    auth_error = _wait_for_authentication(page, payload)
    if auth_error is not None:
        return auth_error

    if not live:
        return _guided_without_live_clicks(page, payload, meetings)

    return _live_add(page, payload, meetings)
