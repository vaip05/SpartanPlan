import asyncio

# Python 3.14 does not create a default event loop for the main thread.
asyncio.set_event_loop(asyncio.new_event_loop())

from uagents import Bureau  # noqa: E402

from config import BUREAU_PORT  # noqa: E402
from coordinator import agent as coordinator  # noqa: E402
from listing_reader import agent as listing_reader  # noqa: E402
from price_checker import agent as price_checker  # noqa: E402
from product_reader import agent as product_reader  # noqa: E402

bureau = Bureau(
    agents=[coordinator, listing_reader, product_reader, price_checker],
    port=BUREAU_PORT,
)

if __name__ == "__main__":
    print(f"BeforeYouGo coordinator: {coordinator.address}")
    print(f"Listing Reader:          {listing_reader.address}")
    print(f"Product Reader:          {product_reader.address}")
    print(f"Price Checker:           {price_checker.address}")
    print(
        "Agent inspector (connect mailbox here): "
        f"https://agentverse.ai/inspect/?uri=http%3A//127.0.0.1%3A{BUREAU_PORT}&address={coordinator.address}"
    )
    bureau.run()
