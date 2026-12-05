from uagents import Model


class ListingRequest(Model):
    request_id: str
    image_b64: str
    mime_type: str
    user_note: str = ""


class ListingFacts(Model):
    request_id: str
    ok: bool
    error: str | None = None

    platform: str | None = None
    title: str | None = None
    asking_price: float | None = None
    currency: str | None = None
    price_negotiable: bool | None = None
    condition_claimed: str | None = None
    location_text: str | None = None
    posted_ago: str | None = None
    seller_name: str | None = None
    description: str | None = None
    # Model numbers, dimensions, and specs stated in the listing text.
    details: list[str] = []
    photo_count: int | None = None
    missing_info: list[str] = []
