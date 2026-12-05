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
from models import ListingFacts, ListingRequest

agent = Agent(
    name="BeforeYouGo",
    handle="beforeyougo",
    description="Send a screenshot of a secondhand listing and find out if it's worth the trip, and what to offer.",
    readme_path=str(Path(__file__).with_name("README.md")),
    seed=COORDINATOR_SEED,
    port=BUREAU_PORT,
    mailbox=USE_MAILBOX,
    publish_agent_details=USE_MAILBOX,
)
chat = Protocol(spec=chat_protocol_spec)

# request_id -> (user address, start time). In memory: a restart drops in-flight requests.
pending: dict[str, tuple[str, float]] = {}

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


def format_facts(facts: ListingFacts) -> str:
    if facts.asking_price is not None:
        if facts.currency in (None, "USD"):
            price = f"${facts.asking_price:,.0f}"
        else:
            price = f"{facts.asking_price:,.0f} {facts.currency}"
        if facts.price_negotiable is True:
            price += " (negotiable)"
        elif facts.price_negotiable is False:
            price += " (firm)"
    else:
        price = None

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
    lines += ["", "_Price check and the go / stay-home verdict are next._"]
    return "\n".join(lines)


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
    pending[request_id] = (sender, time.monotonic())
    await ctx.send(sender, text_message("Got it. Reading the listing..."))
    await ctx.send(
        listing_reader.address,
        ListingRequest(request_id=request_id, image_b64=image_b64, mime_type=mime_type, user_note=" ".join(text_parts)),
    )


@chat.on_message(ChatAcknowledgement)
async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


@agent.on_message(ListingFacts)
async def handle_listing_facts(ctx: Context, sender: str, facts: ListingFacts):
    entry = pending.pop(facts.request_id, None)
    if entry is None:
        return
    user, _ = entry
    if not facts.ok:
        await ctx.send(user, text_message(facts.error or "I couldn't read that listing."))
        return
    ctx.storage.set(f"listing:{user}", facts.dict())
    await ctx.send(user, text_message(format_facts(facts)))


@agent.on_interval(period=10.0)
async def expire_pending(ctx: Context):
    now = time.monotonic()
    for request_id, (user, started) in list(pending.items()):
        if now - started > SPECIALIST_TIMEOUT_SECONDS:
            del pending[request_id]
            await ctx.send(user, text_message("That took too long on my end. Please send the screenshot again."))


agent.include(chat, publish_manifest=True)
