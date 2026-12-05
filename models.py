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


class ProductRequest(Model):
    request_id: str
    image_b64: str
    mime_type: str
    listing_title: str = ""
    listing_description: str = ""
    asking_price: float | None = None
    condition_claimed: str | None = None
    details: list[str] = []
    location_text: str | None = None
    user_note: str = ""


class ProductFacts(Model):
    request_id: str
    ok: bool
    error: str | None = None

    brand: str | None = None
    model: str | None = None
    variant: str | None = None
    # Canonical name for price lookups, e.g. "Autonomous SmartDesk Pro 53x29".
    product_name: str | None = None
    confidence: float | None = None
    # seller | stock | mixed | unknown
    photo_origin: str | None = None
    photo_origin_reason: str | None = None
    identifying_details: list[str] = []


class PriceRequest(Model):
    request_id: str
    product_name: str
    brand: str | None = None
    model: str | None = None
    variant: str | None = None
    asking_price: float | None = None
    currency: str | None = "USD"
    condition: str | None = None
    location_text: str | None = None


class PriceComp(Model):
    price: float
    # ebay_sold | nearby_ask | model_estimate
    source: str
    title: str | None = None
    url: str | None = None
    location: str | None = None
    # sold | asking
    kind: str | None = None


class PriceFacts(Model):
    request_id: str
    ok: bool
    error: str | None = None

    product_query: str | None = None
    asking_price: float | None = None
    currency: str | None = "USD"
    low: float | None = None
    typical: float | None = None
    high: float | None = None
    comps: list[PriceComp] = []
    summary: str | None = None
