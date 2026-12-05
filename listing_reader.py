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

USER_PROMPT = """Read this one listing screenshot and fill in the schema.
Copy only what is visible. Use null for anything the screenshot does not show.
Keep the description to the text actually on screen, at most a short paragraph.
Buyer's note (may be empty): """

LISTING_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "listing_facts",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "is_listing": {
                    "type": "boolean",
                    "description": "True when the image is a screenshot of a single item listing.",
                },
                "platform": {
                    "type": ["string", "null"],
                    "description": "facebook_marketplace, craigslist, offerup, mercari, ebay, nextdoor, or other.",
                },
                "title": {"type": ["string", "null"], "description": "Listing title as written."},
                "asking_price": {
                    "type": ["number", "null"],
                    "description": "Asking price as a number, with no currency symbol.",
                },
                "currency": {"type": ["string", "null"], "description": "ISO currency code, such as USD."},
                "price_negotiable": {
                    "type": ["boolean", "null"],
                    "description": "True for OBO or negotiable, false for firm, null if unstated.",
                },
                "condition_claimed": {
                    "type": ["string", "null"],
                    "description": "Condition exactly as the seller states it.",
                },
                "location_text": {
                    "type": ["string", "null"],
                    "description": "City, neighborhood, or distance as shown.",
                },
                "posted_ago": {"type": ["string", "null"], "description": "When it was listed, as shown."},
                "seller_name": {"type": ["string", "null"]},
                "description": {
                    "type": ["string", "null"],
                    "description": "Seller description visible in the screenshot, at most a short paragraph.",
                },
                "details": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Model numbers, sizes, dimensions, or specs stated in the text.",
                },
                "photo_count": {
                    "type": ["integer", "null"],
                    "description": "How many listing photos the screenshot indicates, such as from 1/6.",
                },
                "missing_info": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Important facts a buyer would want that the listing does not state.",
                },
            },
            "required": [
                "is_listing",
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
            ],
        },
    },
}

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
            vision_json,
            SYSTEM_PROMPT,
            USER_PROMPT + req.user_note,
            req.image_b64,
            req.mime_type,
            LISTING_RESPONSE_FORMAT,
        )
        facts = to_facts(req.request_id, data)
    except Exception as e:
        ctx.logger.exception("Listing extraction failed")
        facts = ListingFacts(request_id=req.request_id, ok=False, error=f"Couldn't read the listing: {e}")
    await ctx.send(sender, facts)
