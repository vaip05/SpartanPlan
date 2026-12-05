"""Person 1 demo: identify the product and price-check it from a listing screenshot.

Usage:
  python demos/person1_demo.py [path/to/screenshot.png]
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from listing_reader import LISTING_RESPONSE_FORMAT, SYSTEM_PROMPT, USER_PROMPT, to_facts  # noqa: E402
from llm import vision_json  # noqa: E402
from models import PriceRequest, ProductRequest  # noqa: E402
from price_checker import check_price  # noqa: E402
from product_reader import identify_product  # noqa: E402

SAMPLES = ROOT / "samples"
DEFAULT_IMAGE = SAMPLES / "fb_standing_desk.png"


def dump(model) -> dict:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()


def main() -> None:
    image_path = Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_IMAGE).resolve()
    mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
    image_b64 = base64.b64encode(image_path.read_bytes()).decode()
    request_id = str(uuid4())

    print(f"Reading listing from {image_path.name}...")
    listing_data = vision_json(
        SYSTEM_PROMPT,
        USER_PROMPT + "Is this worth driving 20 minutes for? I have a Honda Civic.",
        image_b64,
        mime,
        LISTING_RESPONSE_FORMAT,
    )
    listing = to_facts(request_id, listing_data)
    print(json.dumps(dump(listing), indent=2))
    if not listing.ok:
        raise SystemExit(1)

    print("\nIdentifying product...")
    product = identify_product(
        ProductRequest(
            request_id=request_id,
            image_b64=image_b64,
            mime_type=mime,
            listing_title=listing.title or "",
            listing_description=listing.description or "",
            asking_price=listing.asking_price,
            condition_claimed=listing.condition_claimed,
            details=listing.details,
            location_text=listing.location_text,
            user_note="Is this worth driving 20 minutes for? I have a Honda Civic.",
        )
    )
    product_payload = dump(product)
    print(json.dumps(product_payload, indent=2))
    (SAMPLES / "product_facts_desk.json").write_text(json.dumps(product_payload, indent=2) + "\n")

    print("\nChecking price...")
    price = check_price(
        PriceRequest(
            request_id=request_id,
            product_name=product.product_name or listing.title or "",
            brand=product.brand,
            model=product.model,
            variant=product.variant,
            asking_price=listing.asking_price,
            currency=listing.currency or "USD",
            condition=listing.condition_claimed,
            location_text=listing.location_text,
        )
    )
    price_payload = dump(price)
    print(json.dumps(price_payload, indent=2))
    (SAMPLES / "price_facts_desk.json").write_text(json.dumps(price_payload, indent=2) + "\n")

    print("\nWrote samples/product_facts_desk.json and samples/price_facts_desk.json")


if __name__ == "__main__":
    main()
