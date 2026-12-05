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
import re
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


def decorative_pushbutton(class_name: str) -> bool:
    """PeopleSoft draws each button as three anchors. Left and Right are caps."""
    tokens = {part.lower() for part in (class_name or "").split()}
    return "pspushbutton" in tokens and bool({"left", "right"} & tokens)


def cart_enter_control(element_id: str) -> bool:
    """Add Classes Enter. Proceed and Finish Enrolling use a different id."""
    upper = (element_id or "").upper()
    if "SSR_PB_ADDTOLIST" not in upper:
        return False
    if "SSR_PB_SUBMIT" in upper or "FINISH" in upper:
        return False
    return True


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


def _control_label(item) -> str:
    try:
        tag = (item.evaluate("el => el.tagName") or "").upper()
        if tag == "INPUT":
            return " ".join((item.get_attribute("value") or "").split())
        return " ".join((item.inner_text(timeout=300) or "").split())
    except Exception:
        return ""


def _click_step(page, label: str) -> bool:
    """Click a visible shopping-cart step. Never clicks Finish Enrolling."""
    wanted = " ".join(label.lower().split())
    if not cart_step_allowed(wanted):
        raise RuntimeError(f"Refusing to click {label!r}.")
    if looks_like_finish_page(_page_text(page)):
        raise RuntimeError("Refusing to click on the final enrollment page. Finish Enrolling was not clicked.")
    if wanted == "enter" and _password_visible(page):
        raise RuntimeError("Refusing to press Enter while a password field is visible.")

    candidates = []
    for frame in page.frames:
        try:
            locator = frame.locator("a, button, input[type='button'], input[type='submit']")
            count = min(locator.count(), 100)
        except Exception:
            continue
        for index in range(count):
            item = locator.nth(index)
            try:
                if not item.is_visible():
                    continue
                if decorative_pushbutton(item.get_attribute("class") or ""):
                    continue
                text = _control_label(item)
            except Exception:
                continue
            if " ".join(text.lower().split()) != wanted:
                continue
            candidates.append(item)

    for item in candidates:
        try:
            item.scroll_into_view_if_needed(timeout=1000)
        except Exception:
            pass
        try:
            item.click(timeout=2500)
            return True
        except Exception:
            try:
                item.click(timeout=1500, force=True)
                return True
            except Exception:
                continue
    return False


def _wait_click_step(page, label: str, timeout_seconds: float = 20) -> bool:
    """Poll until a visible control can be clicked. Avoids Playwright retrying a hidden twin."""
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        if _click_step(page, label):
            return True
        page.wait_for_timeout(350)
    return False


def _frame_is_visible(frame) -> bool:
    try:
        if frame.parent_frame is None:
            return True
        return frame.frame_element().is_visible()
    except Exception:
        return False


def _click_hidden_add_to_list(page) -> bool:
    """Fire Add-to-List when the only Enter control is PeopleSoft's hidden cap.

    The rest of the add still follows the visible Next step and the success banner.
    """
    if looks_like_finish_page(_page_text(page)):
        raise RuntimeError("Refusing to click on the final enrollment page. Finish Enrolling was not clicked.")
    if _password_visible(page):
        raise RuntimeError("Refusing to press Enter while a password field is visible.")
    hidden = []
    for frame in page.frames:
        if not _frame_is_visible(frame):
            continue
        try:
            locator = frame.locator("a[id*='SSR_PB_ADDTOLIST'], input[id*='SSR_PB_ADDTOLIST']")
            count = min(locator.count(), 6)
        except Exception:
            continue
        for index in range(count):
            item = locator.nth(index)
            try:
                element_id = item.get_attribute("id") or ""
            except Exception:
                continue
            if not cart_enter_control(element_id):
                continue
            label = _control_label(item)
            if label and not cart_step_allowed(label):
                continue
            try:
                if item.is_visible() and not decorative_pushbutton(item.get_attribute("class") or ""):
                    item.click(timeout=2500)
                    return True
            except Exception:
                pass
            hidden.append(item)
    for item in hidden:
        try:
            item.evaluate("el => el.click()")
            return True
        except Exception:
            continue
    return False


def _class_field_anywhere(page):
    for frame in page.frames:
        for selector in _PROVISIONAL_CLASS_FIELD_SELECTORS:
            try:
                field = frame.locator(selector)
                count = min(field.count(), 6)
            except Exception:
                continue
            for index in range(count):
                element = field.nth(index)
                try:
                    if not element.is_visible():
                        continue
                    if (element.get_attribute("type") or "").lower() == "password":
                        continue
                    return element
                except Exception:
                    continue
    return None


def _added_to_cart_banner(text: str, class_number: str | None = None, course_id: str | None = None) -> bool:
    """True only when the success banner is for this class (not a leftover from the previous add)."""
    body = (text or "").lower()
    if "added to your shopping cart" not in body:
        return False
    markers = [str(class_number or "").lower(), (course_id or "").lower()]
    markers = [marker for marker in markers if marker]
    if not markers:
        return True
    return any(marker in body for marker in markers)


def _on_class_preferences(text: str) -> bool:
    body = (text or "").lower()
    return "enrollment preferences" in body or "class preferences" in body or (
        "select classes to add" in body and "next" in body and "enter class number" not in body
    )


def _wait_for_entry_ready(page, timeout_seconds: float = 20) -> bool:
    """Wait until the Enter Class Number box is stable after an add."""
    deadline = time.time() + timeout_seconds
    stable = 0
    while time.time() < deadline:
        if _password_visible(page):
            page.wait_for_timeout(400)
            continue
        field = _class_field_anywhere(page)
        body = _page_text(page).lower()
        if field is not None and "enter class number" in body and not _on_class_preferences(body):
            stable += 1
            if stable >= 2:
                return True
        else:
            stable = 0
        page.wait_for_timeout(400)
    return _class_field_anywhere(page) is not None


def _term_matches(text: str, term: str) -> bool:
    hay = (text or "").lower()
    words = [word for word in term.lower().replace("-", " ").split() if word]
    return bool(words) and all(word in hay for word in words)


def _term_label(text: str, term: str) -> bool:
    """A short control label for the chosen semester, in either word order."""
    compact = " ".join((text or "").split())
    if not compact or len(compact) > 48 or not _term_matches(compact, term):
        return False
    blocked = ("finish", "drop", "swap", "delete", "payment", "submit", "proceed")
    return not any(word in compact.lower() for word in blocked)


def _term_heads(term: str) -> set[str]:
    """Labels the Select Term list may use for this semester."""
    wanted = " ".join((term or "").lower().split())
    heads = {wanted} if wanted else set()
    parts = wanted.split()
    if len(parts) == 2 and parts[0] == "winter":
        heads.add(f"winter session {parts[1]}")
    return heads


def _term_row_matches(text: str, term: str) -> bool:
    """A Select Term row: the semester on the first line, career and campus underneath."""
    lines = [" ".join(line.split()) for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return False
    heads = _term_heads(term)
    head = lines[0].lower()
    if head in heads:
        return True
    blob = " ".join(lines).lower()
    if len(blob) > 140:
        return False
    return any(blob == name or blob.startswith(name + " ") for name in heads)


def shopping_cart_nav_allowed(label: str) -> bool:
    text = " ".join((label or "").lower().split())
    if text in {"enrollment shopping cart", "enrollment: shopping cart", "shopping cart"}:
        return True
    return False


def term_change_allowed(label: str) -> bool:
    text = " ".join((label or "").lower().split())
    return text in {"change term", "select term"}


def _on_term_picker(text: str) -> bool:
    body = (text or "").lower()
    if "enter class number" in body or "finish enrolling" in body:
        return False
    return "select term" in body or "select a term" in body or "select the term" in body


def _on_shopping_cart(text: str) -> bool:
    """True on the cart itself. A homepage link named Shopping Cart does not count."""
    body = (text or "").lower()
    if "enter class number" in body or "class nbr" in body:
        return True
    if "shopping cart" not in body:
        return False
    return any(
        marker in body
        for marker in ("change term", "cart is empty", "no classes", "added to your shopping cart")
    )


def _click_labeled(page, allow) -> bool:
    """Click a visible link or button whose label the predicate accepts."""
    if _password_visible(page) or looks_like_finish_page(_page_text(page)):
        return False
    candidates = []
    for frame in page.frames:
        try:
            locator = frame.locator("a, button")
            count = min(locator.count(), 120)
        except Exception:
            continue
        for index in range(count):
            item = locator.nth(index)
            try:
                if not item.is_visible():
                    continue
                text = _control_label(item)
            except Exception:
                continue
            if not allow(text):
                continue
            candidates.append((len(" ".join(text.split())), item))
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    for _, item in candidates:
        try:
            item.scroll_into_view_if_needed(timeout=1000)
        except Exception:
            pass
        try:
            item.click(timeout=2500)
            return True
        except Exception:
            try:
                item.click(timeout=1500, force=True)
                return True
            except Exception:
                continue
    return False


def _choose_menu_option(page, names: set[str]) -> bool:
    """Pick a PeopleSoft action-menu option, then Go. Never used for Finish Enrolling."""
    if looks_like_finish_page(_page_text(page)):
        return False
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
                if " ".join(label.lower().split()) not in names:
                    continue
                select.select_option(label=label.strip())
                go = frame.locator("input[value='Go' i]")
                if go.count() and not looks_like_finish_page(_page_text(page)):
                    go.first.click()
                return True
    return False


def _open_enrollment_shopping_cart(page) -> bool:
    """Leave the signed-in homepage for the enrollment shopping cart."""
    names = {"enrollment shopping cart", "enrollment: shopping cart"}
    if _click_labeled(page, shopping_cart_nav_allowed):
        return True
    if _choose_menu_option(page, names):
        return True
    if _click_labeled(page, lambda label: " ".join((label or "").lower().split()) == "enrollment"):
        page.wait_for_timeout(700)
        if _click_labeled(page, shopping_cart_nav_allowed) or _choose_menu_option(page, names | {"shopping cart"}):
            return True
    return False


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
        for name in ("Add Classes", "Add a Class"):
            try:
                link = frame.get_by_role("link", name=name, exact=True)
                if link.count() and link.first.is_visible():
                    _click_step(page, name)
                    return True
            except Exception:
                continue
    return False


def _select_term_radio(page, term: str) -> bool:
    best = None
    best_len = 10**9
    for frame in page.frames:
        try:
            radios = frame.locator("input[type='radio']")
            count = min(radios.count(), 20)
        except Exception:
            continue
        for index in range(count):
            radio = radios.nth(index)
            try:
                row_text = radio.evaluate(
                    "el => ((el.closest('tr') || el.closest('label') || el.parentElement || el).innerText || '')"
                )
            except Exception:
                continue
            if not _term_label(row_text, term):
                continue
            compact_len = len(" ".join(row_text.split()))
            if compact_len < best_len:
                best = radio
                best_len = compact_len
    if best is None:
        return False
    try:
        best.scroll_into_view_if_needed(timeout=1000)
    except Exception:
        pass
    try:
        best.click(timeout=2500)
        return True
    except Exception:
        try:
            best.check(force=True)
            return True
        except Exception:
            return False


def _select_term_option(page, term: str) -> bool:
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
            matches = [label.strip() for label in labels if _term_label(label, term)]
            if not matches:
                continue
            matches.sort(key=len)
            select.select_option(label=matches[0])
            return True
    return False


def _activate(item) -> bool:
    """Click a term row. PeopleSoft listens on the row, not only the blue label."""
    try:
        item.scroll_into_view_if_needed(timeout=1000)
    except Exception:
        pass
    try:
        item.click(timeout=2500)
        return True
    except Exception:
        pass
    try:
        item.evaluate(
            """el => {
              const row = el.closest('a, button, [role="link"], [role="button"], li, .ps-link, .ps_grid-row, .ps_box-grid-row') || el;
              row.click();
            }"""
        )
        return True
    except Exception:
        return False


def _click_term_row(page, term: str) -> bool:
    """Click Spring 2027 (or the chosen term) on the fluid Select Term list."""
    if _password_visible(page) or looks_like_finish_page(_page_text(page)):
        return False
    labels = []
    for head in _term_heads(term):
        parts = head.split()
        labels.append(" ".join(part.capitalize() if part != "sjsu" else part for part in parts))
        labels.append(head)
    seen = []
    for label in labels:
        if label not in seen:
            seen.append(label)
    for frame in page.frames:
        for label in seen:
            try:
                locator = frame.get_by_text(re.compile(rf"^{re.escape(label)}$", re.I))
                count = min(locator.count(), 6)
            except Exception:
                continue
            for index in range(count):
                item = locator.nth(index)
                try:
                    if not item.is_visible():
                        continue
                except Exception:
                    continue
                if _activate(item):
                    return True
        try:
            rows = frame.locator("a, [role='link'], .ps-link, li, .ps_grid-row, .ps_box-grid-row, [id*='TERM']")
            count = min(rows.count(), 40)
        except Exception:
            continue
        for index in range(count):
            item = rows.nth(index)
            try:
                if not item.is_visible():
                    continue
                text = item.inner_text(timeout=400)
            except Exception:
                continue
            if not _term_row_matches(text, term):
                continue
            if _activate(item):
                return True
    return False


def _select_term(page, term: str) -> bool:
    """Click the chosen semester. The fluid list has no Continue button."""
    if looks_like_finish_page(_page_text(page)) or _password_visible(page):
        return False
    if _click_term_row(page, term):
        page.wait_for_timeout(1200)
        return True
    if not (_select_term_radio(page, term) or _select_term_option(page, term)):
        return False
    page.wait_for_timeout(400)
    if not looks_like_finish_page(_page_text(page)):
        _click_step(page, "Continue")
        page.wait_for_timeout(1200)
    return True


def _open_add_classes(page, term: str) -> bool:
    """Open the enrollment shopping cart on the chosen semester, then the class-number box."""
    deadline = time.time() + 40
    term_chosen = False
    while time.time() < deadline:
        if not host_ok(page.url):
            return False
        if _password_visible(page):
            page.wait_for_timeout(500)
            continue
        body = _page_text(page)
        if looks_like_finish_page(body):
            return False
        picker = _on_term_picker(body)
        cart = _on_shopping_cart(body)
        if picker:
            _select_term(page, term)
            page.wait_for_timeout(800)
            continue
        if cart and not term_chosen and not _term_matches(body, term):
            if _click_labeled(page, term_change_allowed):
                page.wait_for_timeout(900)
                continue
        if cart and _term_matches(body, term) and not picker:
            term_chosen = True
        if not cart and not picker:
            if _open_enrollment_shopping_cart(page):
                page.wait_for_timeout(1200)
                continue
        if _class_field_anywhere(page) is not None and (term_chosen or _term_matches(body, term)):
            return True
        if _choose_add_classes(page):
            page.wait_for_timeout(1200)
            continue
        page.wait_for_timeout(700)
    body = _page_text(page)
    return _class_field_anywhere(page) is not None and (term_chosen or _term_matches(body, term))


def _place_one_class(page, class_number: str, course_id: str | None = None) -> str:
    """Enter one class number, click Next on preferences, then wait for a stable cart page."""
    if not host_ok(page.url):
        return "The page left sjsu.edu before the class was added."
    if not _wait_for_entry_ready(page, timeout_seconds=12):
        return "The class number field was not on the page."
    field = _class_field_anywhere(page)
    if field is None:
        return "The class number field was not on the page."
    field.click(timeout=2000)
    field.fill("")
    field.fill(str(class_number))
    if not _wait_click_step(page, "Enter", timeout_seconds=10) and not _click_hidden_add_to_list(page):
        return "The Enter button for the class number was not found."

    # Every class has a preferences step with Next. Ignore leftover banners from earlier adds.
    prefs_deadline = time.time() + 25
    clicked_next = False
    while time.time() < prefs_deadline:
        body = _page_text(page)
        if looks_like_finish_page(body):
            return "Stopped on the final enrollment page. Finish Enrolling was not clicked."
        if _added_to_cart_banner(body, class_number, course_id):
            clicked_next = True
            break
        on_prefs = _on_class_preferences(body) or (
            _class_field_anywhere(page) is None and "next" in body.lower()
        )
        if on_prefs and _wait_click_step(page, "Next", timeout_seconds=4):
            clicked_next = True
            break
        page.wait_for_timeout(300)
    if not clicked_next:
        return "The class review page had no Next button, so it was not placed in the cart."

    page.wait_for_timeout(800)

    # Settle only on a success banner for THIS class, then wait for the entry box again.
    settle_deadline = time.time() + 20
    saw_success = False
    while time.time() < settle_deadline:
        body = _page_text(page)
        if looks_like_finish_page(body):
            return "Stopped on the final enrollment page. Finish Enrolling was not clicked."
        if _added_to_cart_banner(body, class_number, course_id):
            saw_success = True
        if saw_success and _wait_for_entry_ready(page, timeout_seconds=2):
            page.wait_for_timeout(700)
            return ""
        page.wait_for_timeout(350)

    if _added_to_cart_banner(_page_text(page), class_number, course_id):
        return ""
    return f"Class {class_number} did not appear in the shopping cart."


def _live_add(page, payload: dict, meetings: list[dict]) -> dict:
    """Add approved class numbers to the shopping cart. Never clicks Finish Enrolling."""
    term = payload.get("semester") or payload.get("term") or "Spring 2027"
    if not _open_add_classes(page, term):
        return _stopped(
            f"Signed in, but the {term} enrollment shopping cart did not open. The browser is still open. "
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
        if not _wait_for_entry_ready(page, timeout_seconds=15):
            failed.append(
                outcome_row(
                    class_number,
                    "failed",
                    "Add Classes page was not ready for the next class number.",
                    meeting,
                )
            )
            break
        try:
            problem = _place_one_class(page, class_number, meeting.get("course_id"))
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
