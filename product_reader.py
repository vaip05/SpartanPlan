import asyncio

from uagents import Agent, Context

from config import PRODUCT_READER_SEED
from llm import vision_json
from models import ProductFacts, ProductRequest

SYSTEM_PROMPT = """You identify the exact secondhand product in a marketplace listing screenshot.
Use the photo and the listing text together. Prefer a specific brand + model + variant when visible.
Say whether the listing photos look like the seller's own photos or stock / catalog images.
Reply with a single JSON object and nothing else."""

USER_PROMPT = """Identify the product in this listing screenshot and fill in the schema.

Listing title: {title}
Asking price: {price}
Condition claimed: {condition}
Location: {location}
Details from the listing text: {details}
Description: {description}
Buyer's note: {note}
"""

PRODUCT_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "product_facts",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "brand": {
                    "type": ["string", "null"],
                    "description": "Manufacturer or brand name, or null if unknown.",
                },
                "model": {
                    "type": ["string", "null"],
                    "description": "Model name or number, or null if unknown.",
                },
                "variant": {
                    "type": ["string", "null"],
                    "description": "Short size/config only (e.g. 53x29, Size B). No guesses or prose.",
                },
                "product_name": {
                    "type": ["string", "null"],
                    "description": "Canonical full product name for price search.",
                },
                "confidence": {
                    "type": ["number", "null"],
                    "description": "Confidence from 0 to 1 that the identification is correct.",
                },
                "photo_origin": {
                    "type": ["string", "null"],
                    "description": "seller, stock, mixed, or unknown.",
                },
                "photo_origin_reason": {
                    "type": ["string", "null"],
                    "description": "Short reason for the photo_origin judgment.",
                },
                "identifying_details": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Visible cues that identify the product.",
                },
            },
            "required": [
                "brand",
                "model",
                "variant",
                "product_name",
                "confidence",
                "photo_origin",
                "photo_origin_reason",
                "identifying_details",
            ],
        },
    },
}

PRODUCT_FIELDS = {
    "brand",
    "model",
    "variant",
    "product_name",
    "confidence",
    "photo_origin",
    "photo_origin_reason",
    "identifying_details",
}

agent = Agent(name="beforeyougo-product-reader", seed=PRODUCT_READER_SEED, enable_agent_inspector=False)


def _fmt(value) -> str:
    if value is None:
        return "not shown"
    if isinstance(value, list):
        return "; ".join(str(x) for x in value) if value else "none"
    return str(value)


def build_user_prompt(req: ProductRequest) -> str:
    price = f"{req.asking_price}" if req.asking_price is not None else "not shown"
    return USER_PROMPT.format(
        title=_fmt(req.listing_title),
        price=price,
        condition=_fmt(req.condition_claimed),
        location=_fmt(req.location_text),
        details=_fmt(req.details),
        description=_fmt(req.listing_description),
        note=_fmt(req.user_note) if req.user_note else "none",
    )


def to_facts(request_id: str, data: dict) -> ProductFacts:
    fields = {k: v for k, v in data.items() if k in PRODUCT_FIELDS and v is not None}
    fields["identifying_details"] = [str(x) for x in fields.get("identifying_details") or []]
    confidence = fields.get("confidence")
    if isinstance(confidence, (int, float)):
        fields["confidence"] = max(0.0, min(1.0, float(confidence)))
    origin = (fields.get("photo_origin") or "").lower()
    if origin and origin not in {"seller", "stock", "mixed", "unknown"}:
        fields["photo_origin"] = "unknown"
    if not fields.get("product_name") and not fields.get("brand") and not fields.get("model"):
        return ProductFacts(
            request_id=request_id,
            ok=False,
            error="Could not identify a specific product from that listing.",
        )
    return ProductFacts(request_id=request_id, ok=True, **fields)


def identify_product(req: ProductRequest) -> ProductFacts:
    """Blocking helper used by the agent handler and the local demo."""
    data = vision_json(
        SYSTEM_PROMPT,
        build_user_prompt(req),
        req.image_b64,
        req.mime_type,
        PRODUCT_RESPONSE_FORMAT,
    )
    return to_facts(req.request_id, data)


@agent.on_message(ProductRequest, replies=ProductFacts)
async def read_product(ctx: Context, sender: str, req: ProductRequest):
    try:
        facts = await asyncio.to_thread(identify_product, req)
    except Exception as e:
        ctx.logger.exception("Product identification failed")
        facts = ProductFacts(
            request_id=req.request_id,
            ok=False,
            error=f"Couldn't identify the product: {e}",
        )
    await ctx.send(sender, facts)
