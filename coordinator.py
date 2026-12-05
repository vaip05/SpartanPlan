import asyncio
import base64
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import requests
from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    MetadataContent,
    ResourceContent,
    StartSessionContent,
    TextContent,
    chat_protocol_spec,
)
from uagents_core.identity import Identity
from uagents_core.storage import ExternalStorage

from config import BUREAU_PORT, COORDINATOR_SEED, SPECIALIST_TIMEOUT_SECONDS, USE_MAILBOX
from listing_reader import agent as listing_reader
from models import (
    ListingFacts,
    ListingRequest,
    PriceFacts,
    PriceRequest,
    ProductFacts,
    ProductRequest,
)
from price_checker import agent as price_checker
from product_reader import agent as product_reader

agent = Agent(
    name="BeforeYouGo",
    handle="beforeyougo-thy",
    description="Send a screenshot of a secondhand listing and find out if it's worth the trip, and what to offer.",
    readme_path=str(Path(__file__).with_name("README.md")),
    seed=COORDINATOR_SEED,
    port=BUREAU_PORT,
    mailbox=USE_MAILBOX,
    publish_agent_details=USE_MAILBOX,
)
chat = Protocol(spec=chat_protocol_spec)

# request_id -> in-flight pipeline state. Restart drops everything.
sessions: dict[str, dict] = {}

WELCOME = (
    "Send me a screenshot of one listing from Facebook Marketplace, Craigslist, OfferUp, "
    "or a similar app, and I'll tell you whether it's worth the trip."
)


def chat_message(*content) -> ChatMessage:
    return ChatMessage(timestamp=datetime.now(timezone.utc), msg_id=uuid4(), content=list(content))


def text_message(text: str) -> ChatMessage:
    return chat_message(TextContent(type="text", text=text))


def fetch_image(identity: Identity, item: ResourceContent) -> tuple[str, str]:
    """Return (base64 contents, mime type). Blocking; run with asyncio.to_thread."""
    resources = item.resource if isinstance(item.resource, list) else [item.resource]
    for res in resources:
        candidates = [res.uri] + [res.metadata.get(k) for k in ("url", "uri", "source", "image_url")]
        for uri in candidates:
            if uri and urlparse(uri).scheme in ("http", "https"):
                r = requests.get(uri, timeout=15)
                r.raise_for_status()
                mime = r.headers.get("content-type", "").split(";")[0] or res.metadata.get("mime_type", "")
                return base64.b64encode(r.content).decode(), mime or "image/jpeg"

    # Older ASI:One flow: the image sits in Agentverse storage, readable by this agent's identity.
    data = ExternalStorage(identity=identity).download(str(item.resource_id))
    return data["contents"], data.get("mime_type") or "image/png"


def money(amount: float | None, currency: str | None = "USD") -> str | None:
    if amount is None:
        return None
    if currency in (None, "USD"):
        return f"${amount:,.0f}"
    return f"{amount:,.0f} {currency}"


def format_facts(facts: ListingFacts) -> str:
    price = money(facts.asking_price, facts.currency)
    if price and facts.price_negotiable is True:
        price += " (negotiable)"
    elif price and facts.price_negotiable is False:
        price += " (firm)"

    rows = [
        ("Item", facts.title),
        ("Asking", price),
        ("Condition (seller's claim)", facts.condition_claimed),
        ("Location", facts.location_text),
        ("Platform", facts.platform.replace("_", " ").title() if facts.platform else None),
        ("Posted", facts.posted_ago),
        ("Seller", facts.seller_name),
        ("Photos", str(facts.photo_count) if facts.photo_count else None),
    ]
    lines = ["**Here's what I read from the listing:**", ""]
    lines += [f"- **{label}:** {value or 'not shown'}" for label, value in rows]
    if facts.details:
        lines.append(f"- **Details stated:** {'; '.join(facts.details)}")
    if facts.missing_info:
        lines += ["", "**The listing doesn't say:**"]
        lines += [f"- {x}" for x in facts.missing_info]
    lines += ["", "_Identifying the exact product next._"]
    return "\n".join(lines)


def format_product(facts: ProductFacts) -> str:
    if not facts.ok:
        return facts.error or "I couldn't identify the exact product."

    confidence = f"{facts.confidence:.0%}" if facts.confidence is not None else "not sure"
    origin = {
        "seller": "look like the seller's own photos",
        "stock": "look like stock / catalog photos",
        "mixed": "look mixed (some seller, some stock)",
        "unknown": "are hard to judge (seller vs stock)",
    }.get(facts.photo_origin or "", "are hard to judge (seller vs stock)")

    lines = [
        "**Here's the product I think this is:**",
        "",
        f"- **Product:** {facts.product_name or 'not sure'}",
        f"- **Brand:** {facts.brand or 'not sure'}",
        f"- **Model:** {facts.model or 'not sure'}",
        f"- **Variant:** {facts.variant or 'not shown'}",
        f"- **Confidence:** {confidence}",
        f"- **Photos:** {origin}",
    ]
    if facts.photo_origin_reason:
        lines.append(f"- **Why:** {facts.photo_origin_reason}")
    if facts.identifying_details:
        lines += ["", "**Clues:**"]
        lines += [f"- {x}" for x in facts.identifying_details]
    lines += ["", "_Checking recent prices next._"]
    return "\n".join(lines)


def format_price(facts: PriceFacts) -> str:
    if not facts.ok:
        return facts.error or "I couldn't check the price."

    lines = ["**Price check:**", ""]
    lines.append(f"- **Query:** {facts.product_query or 'not set'}")
    lines.append(f"- **Asking:** {money(facts.asking_price, facts.currency) or 'not shown'}")
    lines.append(
        f"- **Used range:** {money(facts.low, facts.currency) or '?'} – "
        f"{money(facts.high, facts.currency) or '?'} "
        f"(typical {money(facts.typical, facts.currency) or '?'})"
    )
    if facts.summary:
        lines += ["", facts.summary]

    live = [c for c in facts.comps if c.source != "model_estimate"]
    estimates = [c for c in facts.comps if c.source == "model_estimate"]
    if live:
        lines += ["", "**Comps:**"]
        for comp in live[:5]:
            label = money(comp.price, facts.currency) or "?"
            kind = comp.kind or "comp"
            title = comp.title or comp.source
            lines.append(f"- {label} ({comp.source}, {kind}): {title}")
    elif estimates:
        lines += ["", "_No live sold listings parsed; numbers below are model estimates._"]
        for comp in estimates[:3]:
            label = money(comp.price, facts.currency) or "?"
            lines.append(f"- {label}: {comp.title or 'estimate'}")

    lines += ["", "_Go / stay-home verdict is next._"]
    return "\n".join(lines)


def touch(session: dict) -> None:
    session["started"] = time.monotonic()


@chat.on_message(ChatMessage)
async def handle_chat(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(sender, ChatAcknowledgement(timestamp=datetime.now(timezone.utc), acknowledged_msg_id=msg.msg_id))

    text_parts: list[str] = []
    images: list[ResourceContent] = []
    for item in msg.content:
        if isinstance(item, StartSessionContent):
            await ctx.send(sender, chat_message(MetadataContent(type="metadata", metadata={"attachments": "true"})))
        elif isinstance(item, TextContent):
            text_parts.append(item.text)
        elif isinstance(item, ResourceContent):
            images.append(item)

    if not images:
        await ctx.send(sender, text_message(WELCOME))
        return

    try:
        image_b64, mime_type = await asyncio.to_thread(fetch_image, ctx.agent.identity, images[0])
    except Exception:
        ctx.logger.exception("Failed to fetch attachment")
        await ctx.send(sender, text_message("I couldn't open that image. Could you send the screenshot again?"))
        return
    if not mime_type.startswith("image/"):
        await ctx.send(sender, text_message(f"That attachment is {mime_type}, not an image. Please send a screenshot."))
        return

    request_id = str(uuid4())
    user_note = " ".join(text_parts)
    sessions[request_id] = {
        "user": sender,
        "started": time.monotonic(),
        "stage": "listing",
        "image_b64": image_b64,
        "mime_type": mime_type,
        "user_note": user_note,
    }
    await ctx.send(sender, text_message("Got it. Reading the listing..."))
    await ctx.send(
        listing_reader.address,
        ListingRequest(request_id=request_id, image_b64=image_b64, mime_type=mime_type, user_note=user_note),
    )


@chat.on_message(ChatAcknowledgement)
async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


@agent.on_message(ListingFacts)
async def handle_listing_facts(ctx: Context, sender: str, facts: ListingFacts):
    session = sessions.get(facts.request_id)
    if session is None or session.get("stage") != "listing":
        return
    user = session["user"]
    if not facts.ok:
        sessions.pop(facts.request_id, None)
        await ctx.send(user, text_message(facts.error or "I couldn't read that listing."))
        return

    session["listing"] = facts.dict() if hasattr(facts, "dict") else facts.model_dump()
    ctx.storage.set(f"listing:{user}", session["listing"])
    await ctx.send(user, text_message(format_facts(facts)))

    session["stage"] = "product"
    touch(session)
    await ctx.send(user, text_message("Identifying the product..."))
    await ctx.send(
        product_reader.address,
        ProductRequest(
            request_id=facts.request_id,
            image_b64=session["image_b64"],
            mime_type=session["mime_type"],
            listing_title=facts.title or "",
            listing_description=facts.description or "",
            asking_price=facts.asking_price,
            condition_claimed=facts.condition_claimed,
            details=facts.details,
            location_text=facts.location_text,
            user_note=session.get("user_note") or "",
        ),
    )


@agent.on_message(ProductFacts)
async def handle_product_facts(ctx: Context, sender: str, facts: ProductFacts):
    session = sessions.get(facts.request_id)
    if session is None or session.get("stage") != "product":
        return
    user = session["user"]
    listing = session.get("listing") or {}

    await ctx.send(user, text_message(format_product(facts)))
    if facts.ok:
        session["product"] = facts.dict() if hasattr(facts, "dict") else facts.model_dump()
        ctx.storage.set(f"product:{user}", session["product"])

    product_name = facts.product_name or listing.get("title") or ""
    if not product_name:
        sessions.pop(facts.request_id, None)
        await ctx.send(user, text_message("I couldn't get a product name to price-check."))
        return

    session["stage"] = "price"
    touch(session)
    await ctx.send(user, text_message("Checking recent prices..."))
    await ctx.send(
        price_checker.address,
        PriceRequest(
            request_id=facts.request_id,
            product_name=product_name,
            brand=facts.brand,
            model=facts.model,
            variant=facts.variant,
            asking_price=listing.get("asking_price"),
            currency=listing.get("currency") or "USD",
            condition=listing.get("condition_claimed"),
            location_text=listing.get("location_text"),
        ),
    )


@agent.on_message(PriceFacts)
async def handle_price_facts(ctx: Context, sender: str, facts: PriceFacts):
    session = sessions.pop(facts.request_id, None)
    if session is None or session.get("stage") != "price":
        return
    user = session["user"]
    if facts.ok:
        payload = facts.dict() if hasattr(facts, "dict") else facts.model_dump()
        ctx.storage.set(f"price:{user}", payload)
    await ctx.send(user, text_message(format_price(facts)))


@agent.on_interval(period=10.0)
async def expire_sessions(ctx: Context):
    now = time.monotonic()
    for request_id, session in list(sessions.items()):
        if now - session["started"] > SPECIALIST_TIMEOUT_SECONDS:
            del sessions[request_id]
            await ctx.send(
                session["user"],
                text_message("That took too long on my end. Please send the screenshot again."),
            )


agent.include(chat, publish_manifest=True)
