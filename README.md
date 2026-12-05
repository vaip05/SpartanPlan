# SpartanPlan

![tag:innovationlab](https://img.shields.io/badge/innovationlab-3D8BD3)
![tag:hackathon](https://img.shields.io/badge/hackathon-5F43F1)

SpartanPlan is a Fetch.ai multi-agent SJSU course planner. The coordinator and specialists are [uAgents](https://uagents.fetch.ai) on one bureau. They exchange `AgentTask` and `AgentResult` on the `spartanplan` protocol (`ctx.send`), and the coordinator also speaks the Fetch.ai chat protocol so ASI:One can reach it when `SPARTAN_USE_MAILBOX=true`. A student uploads a degree audit, unofficial transcript, transfer-credit report, or academic roadmap. A coordinator sends that work to specialist agents, which read the documents, map remaining requirements, search the course catalog and class schedule, check prerequisites, build conflict-free schedules, and rank them. After the student approves a specific class list, an enrollment agent adds those classes to the one.SJSU shopping cart and stops. It never clicks Finish Enrolling.

The student only talks to the coordinator. Specialists answer the coordinator with structured results that include confidence and a source whenever a fact is uncertain.

Start it with `python -m spartanplan`. That process is a Fetch.ai `Bureau`: one coordinator and nine specialist uAgents.

## Agents

| Agent | Job |
| --- | --- |
| CoordinatorAgent | Chooses the next step from the session. Asks the student when a document, requirement, or approval is missing. |
| DocumentReaderAgent | Reads completed courses, in-progress courses, transfer and AP credit, major, GE, and anything unclear. |
| DegreeAuditAgent | Maps coursework onto the BS Computer Science requirements and flags ambiguous electives. |
| CatalogSearchAgent | Returns description, units, prerequisites, corequisites, level, category, typical term, restrictions, and related components. |
| CurrentClassSearchAgent | Returns class number, section, time, instructor, location, mode, seat status, and permission requirements. |
| PrerequisiteCheckerAgent | Drops courses whose prerequisites are not already completed. |
| SchedulePlannerAgent | Builds schedules with no time conflicts, duplicate courses, missing labs, unit-limit violations, or invalid career/session combinations. |
| ScheduleRankingAgent | Orders schedules by graduation progress, an easier week, or open seats. |
| EnrollmentCartAgent | MySJSU shopping-cart **execution** agent. Adds only approved class numbers after verified student approval, returns a successful/failed/skipped summary, then stops. |
| MonitoringAgent | Watches for closed sections, instructor changes, and time changes, then proposes a replacement. |

The coordinator does not run a fixed pipeline. An unreadable file stops before the audit. An unsupported major stops before the catalog search. A missing prerequisite removes that course and says why. A full section is replaced before anything is added to the cart. If no schedule fits, one preference is relaxed at a time. Follow-up questions such as "What classes do I still need?" are answered from the saved session.

## Demo

Maya Chen is a junior in Computer Science. Her sample transcript, degree audit, AP credit report, and roadmap are in `samples/spartanplan/`. The demo request is Spring 2027, 15 units, no class before 10:00, and Fridays off.

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python agent.py
```

`python agent.py` starts the Fetch.ai bureau and registers the coordinator with Agentverse (`mailbox=True`). Set `SPARTAN_USE_MAILBOX=false` to keep the same agents local-only. `python -m spartanplan` is the same entry.

Open http://127.0.0.1:8080 and choose **Run the Maya Chen demo**. The desk log shows each agent as it works. Compare the schedules, select one, and approve the class list in the confirmation dialog. The cart view then shows the classes in a simulated one.SJSU cart with **Finish Enrolling** left unclicked.

The session is saved under `spartanplan/data/sessions/`. Come back and ask:

- What classes do I still need?
- Why was CS 157A rejected?
- Did any of my selected classes fill up?
- Find a replacement for CS 146.
- Show me the schedule with Fridays off.

To print that same route in the terminal without the web server:

```bash
python -m spartanplan.demo
```

## Modes

**Mock mode** uses the demo catalog and a simulated shopping cart. It does not contact MySJSU / one.SJSU. Course numbers and titles follow the public SJSU Computer Science curriculum. Times, rooms, seats, and instructors are demo data. Use this for local testing without touching a real student account.

**Browser mode** runs only after the student approves a class list. Headed Google Chrome (`channel="chrome"`, `headless=False`) opens the MySJSU portal. The student enters credentials and completes Duo MFA manually. SpartanPlan never asks for, types, transmits, or stores passwords or authentication cookies. It never enrolls, drops, or swaps classes, and never clicks Finish Enrolling. Replacement sections still require a fresh approval.

Live Add-to-Cart clicks stay **disabled by default** (`SPARTAN_LIVE_CART=false`). Until university authorization verifies real MySJSU navigation, browser mode opens the portal after login and returns a guided summary listing each approved class as skipped rather than inventing unverified page selectors. Set `SPARTAN_LIVE_CART=true` only after those selectors are verified.

```bash
pip install -r requirements.txt
```

Google Chrome must already be installed. Playwright launches that app instead of its own Chromium build. Then choose **Browser cart** in the form. Browser sessions are ephemeral (no on-disk login profile), so this is a new Chrome window, not a tab in a Chrome you already have open.

### Cart execution flow

1. Ranked schedules appear in **review**. Select one.
2. Confirm the exact class numbers. Approve adding them to the shopping cart.
3. The coordinator sends a structured `place_cart` task (semester, class numbers, verified approval) to EnrollmentCartAgent.
4. Mock mode simulates the cart. Browser mode launches Playwright, waits for authentication, then either guides manual adds or (if live cart is enabled) uses provisional cart controls.
5. The agent returns a summary of **successful**, **failed**, and **skipped** additions. Nothing is enrolled.

## Tests

```bash
python -m unittest discover -s tests/spartanplan -v
```

The tests cover document parsing, requirement matching, prerequisite validation, schedule conflicts, ranking, shopping-cart placement, and the coordinator's routing. They do not need an API key or a browser.

## Configuration

SpartanPlan runs the demo with no keys. These environment variables are optional:

| Variable | Default | Purpose |
| --- | --- | --- |
| `SPARTAN_PORT` | `8041` | uAgents bureau port |
| `SPARTAN_WEB_PORT` | `8080` | Web desk port |
| `SPARTAN_USE_MAILBOX` | `true` | Register the coordinator on Agentverse and accept ASI:One chat |
| `SPARTAN_STEP_DELAY` | `0.45` | Pause between specialists so the desk log is visible |
| `SPARTAN_TASK_TIMEOUT` | `30` | Specialist task timeout (seconds) |
| `SPARTAN_CART_TIMEOUT` | `300` | Cart execution timeout (covers manual login + Duo) |
| `SPARTAN_AUTH_WAIT` | `180` | Max seconds to wait for MySJSU authentication |
| `SPARTAN_LIVE_CART` | `false` | Enable provisional live Add-to-Cart clicks (keep off until SJSU authorization) |
| `SPARTAN_MYSJSU_URL` | SJSU Okta → Campus Solutions SSO URL | Portal URL opened in browser mode |
| `SPARTAN_DATA_DIR` | `spartanplan/data` | Sessions and logs |
| `SPARTAN_COORDINATOR_SEED` and the other `SPARTAN_*_SEED` values | local dev seeds | Stable agent addresses |

The coordinator speaks the Fetch.ai chat protocol, so ASI:One can message it after the mailbox is connected. While `python agent.py` is running, open the Agentverse inspector link printed at startup, sign in, and choose **Connect** then **Mailbox**. In ASI:One, mention `@spartanplan`. `plan demo` runs Maya Chen's plan. The web desk remains the full interface.

Logs are written to `spartanplan/data/logs/spartanplan.log`. A specialist that times out is retried, then the coordinator stops and reports that nothing was enrolled.
