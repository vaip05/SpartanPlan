import asyncio
import logging

# Python 3.14 does not create a default event loop for the main thread.
asyncio.set_event_loop(asyncio.new_event_loop())

from uagents import Bureau  # noqa: E402

from spartanplan.agents.coordinator import agent as coordinator  # noqa: E402
from spartanplan.agents.specialists import AGENTS  # noqa: E402
from spartanplan.config import BUREAU_PORT, DATA_DIR, LIVE_CART_ENABLED, WEB_HOST, WEB_PORT  # noqa: E402
from spartanplan.web import start_web  # noqa: E402


def setup_logging() -> None:
    DATA_DIR.joinpath("logs").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[
            logging.FileHandler(DATA_DIR / "logs" / "spartanplan.log"),
            logging.StreamHandler(),
        ],
    )


def main() -> None:
    setup_logging()
    start_web()
    order = [
        "DocumentReaderAgent",
        "DegreeAuditAgent",
        "CatalogSearchAgent",
        "CurrentClassSearchAgent",
        "PrerequisiteCheckerAgent",
        "SchedulePlannerAgent",
        "ScheduleRankingAgent",
        "EnrollmentCartAgent",
        "MonitoringAgent",
    ]
    bureau = Bureau(
        agents=[coordinator, *[AGENTS[name] for name in order]],
        port=BUREAU_PORT,
        network="testnet",
    )
    print(f"SpartanPlan desk:  http://{WEB_HOST}:{WEB_PORT}")
    print("Runtime:           Fetch.ai uAgents bureau, protocol spartanplan/1.0.0")
    print(f"Coordinator:       {coordinator.address}")
    for name in order:
        print(f"{name + ':':<26} {AGENTS[name].address}")
    print("Mock mode needs no MySJSU login. Browser mode waits for you to log in and never clicks Finish Enrolling.")
    print(
        "Live cart clicks:  "
        + ("ENABLED (SPARTAN_LIVE_CART=true)" if LIVE_CART_ENABLED else "disabled (default; set SPARTAN_LIVE_CART=true only after SJSU authorization)")
    )
    print(
        "Agent inspector: "
        f"https://agentverse.ai/inspect/?uri=http%3A//127.0.0.1%3A{BUREAU_PORT}&address={coordinator.address}"
    )
    bureau.run()


if __name__ == "__main__":
    main()
