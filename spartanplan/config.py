import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = Path(__file__).resolve().parent
SAMPLES = ROOT / "samples" / "spartanplan"

DATA_DIR = Path(os.getenv("SPARTAN_DATA_DIR", PACKAGE / "data"))
WEB_HOST = os.getenv("SPARTAN_WEB_HOST", "127.0.0.1")
WEB_PORT = int(os.getenv("SPARTAN_WEB_PORT", "8080"))
BUREAU_PORT = int(os.getenv("SPARTAN_PORT", "8041"))
# The coordinator is a Fetch.ai Agentverse agent unless this is turned off.
USE_MAILBOX = os.getenv("SPARTAN_USE_MAILBOX", "true").lower() == "true"
STEP_DELAY_SECONDS = float(os.getenv("SPARTAN_STEP_DELAY", "0.45"))
TASK_TIMEOUT_SECONDS = float(os.getenv("SPARTAN_TASK_TIMEOUT", "30"))
# Browser cart waits for manual login + Duo; keep this well above auth wait.
CART_TIMEOUT_SECONDS = float(os.getenv("SPARTAN_CART_TIMEOUT", "300"))
AUTH_WAIT_SECONDS = float(os.getenv("SPARTAN_AUTH_WAIT", "180"))
# Live MySJSU clicks stay off until university authorization verifies navigation.
LIVE_CART_ENABLED = os.getenv("SPARTAN_LIVE_CART", "false").lower() == "true"
MYSJSU_URL = os.getenv(
    "SPARTAN_MYSJSU_URL",
    "https://sjsu.okta.com/app/sanjosestateuniversity_psghcampussolutions_1/exkk56vvg5sVa0tkH0x7/sso/saml",
)
UNIT_CAP = 18

COORDINATOR_SEED = os.getenv("SPARTAN_COORDINATOR_SEED", "spartanplan-coordinator-dev")
DOCUMENT_READER_SEED = os.getenv("SPARTAN_DOCUMENT_READER_SEED", "spartanplan-document-reader-dev")
DEGREE_AUDIT_SEED = os.getenv("SPARTAN_DEGREE_AUDIT_SEED", "spartanplan-degree-audit-dev")
CATALOG_SEED = os.getenv("SPARTAN_CATALOG_SEED", "spartanplan-catalog-dev")
SECTION_SEED = os.getenv("SPARTAN_SECTION_SEED", "spartanplan-sections-dev")
PREREQ_SEED = os.getenv("SPARTAN_PREREQ_SEED", "spartanplan-prereq-dev")
PLANNER_SEED = os.getenv("SPARTAN_PLANNER_SEED", "spartanplan-planner-dev")
RANKER_SEED = os.getenv("SPARTAN_RANKER_SEED", "spartanplan-ranker-dev")
CART_SEED = os.getenv("SPARTAN_CART_SEED", "spartanplan-cart-dev")
MONITOR_SEED = os.getenv("SPARTAN_MONITOR_SEED", "spartanplan-monitor-dev")

CATALOG_SOURCE = (
    "SpartanPlan Computer Science course list. Descriptions and prerequisites are "
    "kept locally. Class numbers, times, rooms, instructors, and open seats come "
    "from the published SJSU class schedule when SPARTAN_SCHEDULE=live."
)
