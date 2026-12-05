"""Fetch.ai entry point for SpartanPlan.

Starts a uAgents bureau: the coordinator (Agentverse mailbox + chat protocol)
and nine specialist agents on the spartanplan protocol, including the
EnrollmentCartAgent shopping-cart execution agent.
"""

from spartanplan.run import main

if __name__ == "__main__":
    main()
