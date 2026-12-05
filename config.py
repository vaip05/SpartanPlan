import os

from dotenv import load_dotenv

load_dotenv()

ASI1_API_KEY = os.environ["ASI1_API_KEY"]
ASI1_BASE_URL = os.getenv("ASI1_BASE_URL", "https://api.asi1.ai/v1")
VISION_MODEL = os.getenv("VISION_MODEL", "asi1")
TEXT_MODEL = os.getenv("TEXT_MODEL", "asi1")

COORDINATOR_SEED = os.environ["COORDINATOR_SEED"]
LISTING_READER_SEED = os.environ["LISTING_READER_SEED"]
PRODUCT_READER_SEED = os.getenv("PRODUCT_READER_SEED", "beforeyougo-product-reader-dev")
PRICE_CHECKER_SEED = os.getenv("PRICE_CHECKER_SEED", "beforeyougo-price-checker-dev")
BUREAU_PORT = int(os.getenv("BUREAU_PORT", "8001"))
USE_MAILBOX = os.getenv("USE_MAILBOX", "true").lower() == "true"

# How long each pipeline stage (listing / product / price) may take before the
# coordinator tells the user it failed. Timer resets when a stage completes.
SPECIALIST_TIMEOUT_SECONDS = 120
