import asyncio
import re

from uagents import Agent, Context

from config import LISTING_READER_SEED
from llm import vision_json
from models import ListingFacts, ListingRequest

SYSTEM_PROMPT = """You read screenshots of secondhand marketplace listings (Facebook Marketplace,
Craigslist, OfferUp, eBay local, Mercari, Nextdoor, and similar) and extract facts.
Only report what is visible in the screenshot. Never guess a value that is not shown; use null.
Reply with a single JSON object and nothing else."""

USER_PROMPT = """Extract this JSON from the screenshot:
{
  "is_listing": true if this is a screenshot of a single item listing, else false,
  "platform": "facebook_marketplace" | "craigslist" | "offerup" | "mercari" | "ebay" | "nextdoor" | "other" | null,
  "title": listing title as written,
  "asking_price": number only, no currency symbol (e.g. 1200), or null,
  "currency": ISO code such as "USD", or null,
  "price_negotiable": true if it says OBO / negotiable / make an offer, false if it says firm, else null,
  "condition_claimed": condition exactly as the seller states it (e.g. "Used - Like New"), or null,
  "location_text": city/neighborhood/distance as shown, or null,
  "posted_ago": when it was listed as shown (e.g. "3 days ago"), or null,
  "seller_name": seller display name, or null,
  "description": the seller's description text, or null,
  "details": list of model numbers, sizes, dimensions, or specs stated in the text,
  "photo_count": number of listing photos the screenshot indicates (e.g. from "1/6" or thumbnails), or null,
  "missing_info": list of important facts a buyer would want that the listing does not state
}
Buyer's note (may be empty): """

LISTING_FIELDS = {
    "platform",
    "title",
    "asking_price",
    "currency",
    "price_negotiable",
    "condition_claimed",
    "location_text",
    "posted_ago",
    "seller_name",
    "description",
    "details",
    "photo_count",
    "missing_info",
}

# The Agentverse inspector can't pick an agent when several in one Bureau expose its endpoints.
agent = Agent(name="beforeyougo-listing-reader", seed=LISTING_READER_SEED, enable_agent_inspector=False)


def to_price(value) -> float | None:
    if value is None or isinstance(value, (int, float)):
        return value
    digits = re.sub(r"[^\d.]", "", str(value))
    return float(digits) if digits else None


def to_facts(request_id: str, data: dict) -> ListingFacts:
    if not data.get("is_listing", True):
        return ListingFacts(
            request_id=request_id,
            ok=False,
            error="That image doesn't look like a single marketplace listing.",
        )
    fields = {k: v for k, v in data.items() if k in LISTING_FIELDS and v is not None}
    fields["asking_price"] = to_price(fields.get("asking_price"))
    for key in ("details", "missing_info"):
        fields[key] = [str(x) for x in fields.get(key) or []]
    return ListingFacts(request_id=request_id, ok=True, **fields)


@agent.on_message(ListingRequest, replies=ListingFacts)
async def read_listing(ctx: Context, sender: str, req: ListingRequest):
    try:
        data = await asyncio.to_thread(
            vision_json, SYSTEM_PROMPT, USER_PROMPT + req.user_note, req.image_b64, req.mime_type
        )
        facts = to_facts(req.request_id, data)
    except Exception as e:
        ctx.logger.exception("Listing extraction failed")
        facts = ListingFacts(request_id=req.request_id, ok=False, error=f"Couldn't read the listing: {e}")
    await ctx.send(sender, facts)
