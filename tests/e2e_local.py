"""End-to-end check without ASI:One: a fake user agent sends a screenshot URL to the coordinator.

Usage: python tests/e2e_local.py [path/to/screenshot.png]
"""

import asyncio
import functools
import http.server
import os
import sys
import threading
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Test identities and no mailbox, so this never touches the real Agentverse registration.
os.environ.update(
    COORDINATOR_SEED="beforeyougo-e2e-coordinator",
    LISTING_READER_SEED="beforeyougo-e2e-listing-reader",
    USE_MAILBOX="false",
)
asyncio.set_event_loop(asyncio.new_event_loop())

from uagents import Agent, Bureau, Context  # noqa: E402
from uagents_core.contrib.protocols.chat import (  # noqa: E402
    ChatAcknowledgement,
    ChatMessage,
    Resource,
    ResourceContent,
    StartSessionContent,
    TextContent,
)

from coordinator import agent as coordinator, chat_message  # noqa: E402
from listing_reader import agent as listing_reader  # noqa: E402

image = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "samples" / "fb_standing_desk.png").resolve()
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(image.parent))
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
image_url = f"http://127.0.0.1:{server.server_port}/{image.name}"

user = Agent(name="fake-asi-one-user", seed="beforeyougo-e2e-user")


@user.on_event("startup")
async def send_screenshot(ctx: Context):
    await ctx.send(
        coordinator.address,
        chat_message(
            StartSessionContent(type="start-session"),
            TextContent(type="text", text="Is this worth driving 20 minutes for?"),
            ResourceContent(
                type="resource",
                resource_id=uuid4(),
                resource=Resource(uri=image_url, metadata={"mime_type": "image/png", "role": "image"}),
            ),
        ),
    )


@user.on_message(ChatMessage)
async def print_reply(ctx: Context, sender: str, msg: ChatMessage):
    for item in msg.content:
        text = getattr(item, "text", "")
        print(f"\n--- coordinator sent {item.type} ---")
        print(text or getattr(item, "metadata", ""))
        if any(marker in text for marker in ("what I read", "couldn't", "took too long", "doesn't look like")):
            os._exit(0)


@user.on_message(ChatAcknowledgement)
async def ignore_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


Bureau(agents=[coordinator, listing_reader, user], port=8011).run()
