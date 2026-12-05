import asyncio
import re
import statistics
from urllib.parse import quote_plus

import requests
from uagents import Agent, Context

from config import PRICE_CHECKER_SEED
from llm import text_json
from models import PriceComp, PriceFacts, PriceRequest

agent = Agent(name="beforeyougo-price-checker", seed=PRICE_CHECKER_SEED, enable_agent_inspector=False)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

ESTIMATE_SYSTEM = """You estimate used-market prices for a secondhand product when live
sold listings are sparse. Be conservative. Prefer nulls over invented comps.
Reply with a single JSON object and nothing else."""

ESTIMATE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "price_estimate",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "low": {"type": ["number", "null"]},
                "typical": {"type": ["number", "null"]},
                "high": {"type": ["number", "null"]},
                "summary": {"type": ["string", "null"]},
                "comps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "price": {"type": "number"},
                            "title": {"type": ["string", "null"]},
                            "kind": {"type": ["string", "null"]},
                        },
                        "required": ["price", "title", "kind"],
                    },
                },
            },
            "required": ["low", "typical", "high", "summary", "comps"],
        },
    },
}


def search_query(req: PriceRequest) -> str:
    # Prefer a short brand+model string for marketplace search. Long free-text
    # variants (color notes, guesses) just poison eBay queries.
    if req.brand and req.model:
        base = f"{req.brand} {req.model}".strip()
    else:
        base = (req.product_name or "").strip()
    variant = (req.variant or "").strip()
    if variant and len(variant) <= 40 and variant.lower() not in base.lower():
        return f"{base} {variant}".strip()
    return base


def _parse_price(text: str) -> float | None:
    cleaned = text.replace(",", "")
    match = re.search(r"\$?\s*(\d+(?:\.\d{1,2})?)", cleaned)
    if not match:
        return None
    value = float(match.group(1))
    return value if 1 <= value <= 100_000 else None


def fetch_ebay_sold(query: str, limit: int = 8) -> list[PriceComp]:
    """Best-effort scrape of eBay completed/sold results. Returns [] on failure."""
    url = (
        "https://www.ebay.com/sch/i.html"
        f"?_nkw={quote_plus(query)}&LH_Sold=1&LH_Complete=1&_ipg=20&rt=nc"
    )
    try:
        response = requests.get(url, headers=HEADERS, timeout=20)
        response.raise_for_status()
    except Exception:
        return []

    html = response.text
    comps: list[PriceComp] = []
    # Match common sold-result card markup: title then a sold price nearby.
    pattern = re.compile(
        r's-item__title[^>]*>(?:<!--.*?-->)?\s*(?:<span[^>]*>)?([^<]{8,160})'
        r'.*?s-item__price[^>]*>\s*(?:<span[^>]*>)?\s*([^<]{1,40})',
        re.IGNORECASE | re.DOTALL,
    )
    for title, price_text in pattern.findall(html):
        title = re.sub(r"\s+", " ", title).strip()
        if not title or title.lower().startswith("shop on ebay"):
            continue
        price = _parse_price(price_text)
        if price is None:
            continue
        comps.append(
            PriceComp(
                price=price,
                source="ebay_sold",
                title=title[:160],
                url=url,
                kind="sold",
            )
        )
        if len(comps) >= limit:
            break

    if comps:
        return comps

    # Fallback: collect sold prices even if titles did not match the card pattern.
    for price_text in re.findall(r's-item__price[^>]*>\s*(?:<span[^>]*>)?\s*([^<]{1,40})', html, re.I):
        price = _parse_price(price_text)
        if price is None:
            continue
        comps.append(
            PriceComp(
                price=price,
                source="ebay_sold",
                title=query,
                url=url,
                kind="sold",
            )
        )
        if len(comps) >= limit:
            break
    return comps


def fetch_ebay_asks(query: str, location: str | None, limit: int = 5) -> list[PriceComp]:
    """Best-effort scrape of active eBay asks as a proxy for nearby asking prices."""
    loc = quote_plus(location) if location else ""
    url = f"https://www.ebay.com/sch/i.html?_nkw={quote_plus(query)}&LH_BIN=1&_ipg=20"
    if loc:
        url += f"&_stpos={loc}&_sadis=100"
    try:
        response = requests.get(url, headers=HEADERS, timeout=20)
        response.raise_for_status()
    except Exception:
        return []

    html = response.text
    comps: list[PriceComp] = []
    pattern = re.compile(
        r's-item__title[^>]*>(?:<!--.*?-->)?\s*(?:<span[^>]*>)?([^<]{8,160})'
        r'.*?s-item__price[^>]*>\s*(?:<span[^>]*>)?\s*([^<]{1,40})',
        re.IGNORECASE | re.DOTALL,
    )
    for title, price_text in pattern.findall(html):
        title = re.sub(r"\s+", " ", title).strip()
        if not title or title.lower().startswith("shop on ebay"):
            continue
        price = _parse_price(price_text)
        if price is None:
            continue
        comps.append(
            PriceComp(
                price=price,
                source="nearby_ask",
                title=title[:160],
                url=url,
                location=location,
                kind="asking",
            )
        )
        if len(comps) >= limit:
            break
    return comps


def estimate_with_model(req: PriceRequest, query: str) -> tuple[dict, list[PriceComp]]:
    prompt = f"""Estimate a used-market price range for this product.

Product: {query}
Brand: {req.brand or "unknown"}
Model: {req.model or "unknown"}
Variant: {req.variant or "unknown"}
Condition: {req.condition or "unknown"}
Asking price on the listing: {req.asking_price if req.asking_price is not None else "unknown"}
Location: {req.location_text or "unknown"}

Return low / typical / high in USD for a private-party used sale.
Add up to 3 example comps with source-quality guesses; set kind to "sold" or "asking".
"""
    data = text_json(ESTIMATE_SYSTEM, prompt, ESTIMATE_FORMAT)
    comps = []
    for item in data.get("comps") or []:
        try:
            comps.append(
                PriceComp(
                    price=float(item["price"]),
                    source="model_estimate",
                    title=item.get("title"),
                    kind=item.get("kind") or "sold",
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return data, comps


def summarize_range(sold: list[PriceComp], asks: list[PriceComp], asking: float | None) -> dict:
    sold_prices = sorted(c.price for c in sold)
    ask_prices = sorted(c.price for c in asks)
    if sold_prices:
        low = sold_prices[0]
        high = sold_prices[-1]
        typical = statistics.median(sold_prices)
        summary = f"Based on {len(sold_prices)} recent eBay sold listings."
        if ask_prices:
            summary += f" Active asks nearby the search range from ${ask_prices[0]:,.0f} to ${ask_prices[-1]:,.0f}."
        if asking is not None:
            if asking > high * 1.15:
                summary += f" The ${asking:,.0f} ask is above recent solds."
            elif asking < low * 0.85:
                summary += f" The ${asking:,.0f} ask is below recent solds."
            else:
                summary += f" The ${asking:,.0f} ask sits near the sold range."
        return {"low": low, "typical": typical, "high": high, "summary": summary}
    if ask_prices:
        return {
            "low": ask_prices[0],
            "typical": statistics.median(ask_prices),
            "high": ask_prices[-1],
            "summary": f"No sold comps found; using {len(ask_prices)} active asking prices.",
        }
    return {}


def check_price(req: PriceRequest) -> PriceFacts:
    """Blocking helper used by the agent handler and the local demo."""
    query = search_query(req)
    if not query:
        return PriceFacts(request_id=req.request_id, ok=False, error="No product name to price-check.")

    sold = fetch_ebay_sold(query)
    asks = fetch_ebay_asks(query, req.location_text)
    comps = sold + asks
    range_data = summarize_range(sold, asks, req.asking_price)

    if not range_data:
        try:
            estimate, estimate_comps = estimate_with_model(req, query)
        except Exception as e:
            return PriceFacts(
                request_id=req.request_id,
                ok=False,
                error=f"Couldn't price-check that product: {e}",
                product_query=query,
                asking_price=req.asking_price,
                currency=req.currency or "USD",
            )
        comps = estimate_comps
        range_data = {
            "low": estimate.get("low"),
            "typical": estimate.get("typical"),
            "high": estimate.get("high"),
            "summary": estimate.get("summary")
            or "Live sold listings were unavailable; range is a model estimate.",
        }
        if range_data["typical"] is None and not comps:
            return PriceFacts(
                request_id=req.request_id,
                ok=False,
                error="Couldn't find sold comps or a usable price estimate.",
                product_query=query,
                asking_price=req.asking_price,
                currency=req.currency or "USD",
                summary=range_data["summary"],
            )

    return PriceFacts(
        request_id=req.request_id,
        ok=True,
        product_query=query,
        asking_price=req.asking_price,
        currency=req.currency or "USD",
        low=range_data.get("low"),
        typical=range_data.get("typical"),
        high=range_data.get("high"),
        comps=comps,
        summary=range_data.get("summary"),
    )


@agent.on_message(PriceRequest, replies=PriceFacts)
async def handle_price(ctx: Context, sender: str, req: PriceRequest):
    try:
        facts = await asyncio.to_thread(check_price, req)
    except Exception as e:
        ctx.logger.exception("Price check failed")
        facts = PriceFacts(
            request_id=req.request_id,
            ok=False,
            error=f"Couldn't price-check that product: {e}",
            product_query=req.product_name,
            asking_price=req.asking_price,
            currency=req.currency or "USD",
        )
    await ctx.send(sender, facts)
