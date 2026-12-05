import os

from dotenv import load_dotenv

load_dotenv()

ASI1_API_KEY = os.environ["ASI1_API_KEY"]
ASI1_BASE_URL = os.getenv("ASI1_BASE_URL", "https://api.asi1.ai/v1")
VISION_MODEL = os.getenv("VISION_MODEL", "asi1")
TEXT_MODEL = os.getenv("TEXT_MODEL", "asi1")

COORDINATOR_SEED = os.environ["COORDINATOR_SEED"]
LISTING_READER_SEED = os.environ["LISTING_READER_SEED"]
BUREAU_PORT = int(os.getenv("BUREAU_PORT", "8001"))
USE_MAILBOX = os.getenv("USE_MAILBOX", "true").lower() == "true"

# How long the coordinator waits on a specialist before telling the user it failed.
SPECIALIST_TIMEOUT_SECONDS = 60
