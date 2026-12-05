# SpartanPlan

![tag:innovationlab](https://img.shields.io/badge/innovationlab-3D8BD3)
![tag:hackathon](https://img.shields.io/badge/hackathon-5F43F1)

SpartanPlan is a Fetch.ai multi-agent SJSU course planner. A student uploads a degree audit, unofficial transcript (text or PDF), transfer-credit report, or academic roadmap. A coordinator routes that work to specialist uAgents, which read the documents, map remaining BS Computer Science requirements, search the catalog and published class schedule, check prerequisites, build conflict-free schedules with OR-Tools, rank them, and surface Rate My Professors scores. After the student approves a specific class list, an enrollment agent adds those classes to the one.SJSU shopping cart and stops. It never clicks Finish Enrolling.

The student only talks to the coordinator. Specialists answer with structured results that include confidence and a source whenever a fact is uncertain. Start it with `python agent.py` or `python -m spartanplan`. That process is a Fetch.ai `Bureau`: one coordinator and nine specialists on the `spartanplan` protocol. The coordinator also speaks the Fetch.ai chat protocol so ASI:One can reach it when `SPARTAN_USE_MAILBOX=true`. Over chat, planning status is held until schedules are ready, then one spoken reply lists the options; the same session continues with select / approve.

## Agents

| Agent | Job |
| --- | --- |
| CoordinatorAgent | Chooses the next step from the session. Asks the student when a document, requirement, or approval is missing. |
| DocumentReaderAgent | Reads completed courses, in-progress courses, transfer and AP credit, major, GE, and anything unclear. Supports pipe-delimited samples and unofficial MySJSU-style transcript PDFs/text. |
| DegreeAuditAgent | Maps coursework onto the BS Computer Science requirements and flags ambiguous electives. |
| CatalogSearchAgent | Returns description, units, prerequisites, corequisites, level, category, typical term, restrictions, and related components. |
| CurrentClassSearchAgent | Returns class number, section, time, instructor, location, mode, seat status, and permission requirements from the published SJSU schedule (or the demo catalog). |
| PrerequisiteCheckerAgent | Drops courses whose prerequisites are not already completed. |
| SchedulePlannerAgent | Builds schedules with no time conflicts, duplicate courses, missing labs, unit-limit violations, or invalid career/session combinations. |
| ScheduleRankingAgent | Orders schedules by graduation progress, an easier week, or open seats. |
| EnrollmentCartAgent | MySJSU shopping-cart **execution** agent. Adds only approved class numbers after verified student approval, returns a successful/failed/skipped summary, then stops. |
| MonitoringAgent | Watches for closed sections, instructor changes, and time changes, then proposes a replacement. |

The coordinator does not run a fixed pipeline. An unreadable file stops before the audit. An unsupported major stops before the catalog search. A missing prerequisite removes that course and says why. A full section is replaced before anything is added to the cart. If no schedule fits, one preference is relaxed at a time. Follow-up questions such as "What classes do I still need?" are answered from the saved session.

## Quick start

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # optional
python agent.py
```

Open http://127.0.0.1:8080. Choose **Run demo** for Maya Chen, or upload your own documents and **Run uploads**. Compare schedules, select one, and approve the class list. The cart view shows the classes with **Finish Enrolling** left unclicked.

Google Chrome must already be installed for browser cart mode. Playwright launches that app (`channel="chrome"`). Sessions are saved under `spartanplan/data/sessions/`.

To print the same Maya Chen route in the terminal without the web server:

```bash
python -m spartanplan.demo
```

## Demo

Maya Chen is a junior in Computer Science. Her sample transcript, degree audit, AP credit report, and roadmap are in `samples/spartanplan/`, including an unofficial transcript PDF (`SpartanPlan_Demo_Transcript_With_Major.pdf`) and a short test transcript (`maya_chen_test_transcript.txt`). The default request is Spring 2027, 15 units, no class before 10:00, and Fridays off.

Come back after a plan and ask:

- What classes do I still need?
- Why was CS 157A rejected?
- Did any of my selected classes fill up?
- Find a replacement for CS 146.
- Show me the schedule with Fridays off.

## ASI:One chat

With the bureau running and the mailbox connected, mention `@spartanplan` in ASI:One. Chat commands map onto the same desk actions:

| Say | What happens |
| --- | --- |
| `plan demo` | Runs Maya Chen in **browser** mode (Spring 2027). Opens Chrome for cart after approval. |
| `plan demo Fall 2026` | Same demo for another semester (units can be named the same way). |
| `plan demo mock` | Demo with the simulated cart (no MySJSU login). |
| `select 1` | Picks the ranked schedule (also `pick 2`, `choose schedule 3`). |
| `approve` | Confirms adding those class numbers to the shopping cart. |
| `cancel` / `no` | Clears the pending cart confirmation. |
| `recheck seats` | Asks MonitoringAgent to recheck open seats. |

Follow-up questions use the saved session the same way as the web desk. Timeline chatter is rewritten into short spoken sentences so ASI:One can read the plan aloud. The web desk at http://127.0.0.1:8080 remains the full interface.

## Modes

**Mock mode** uses the demo catalog path and a simulated shopping cart. It does not contact MySJSU / one.SJSU. Course numbers and titles follow the public SJSU Computer Science curriculum. Use this for local testing without touching a real student account.

**Browser mode** runs only after the student approves a class list. Headed Google Chrome opens the MySJSU portal. The student enters credentials and completes Duo MFA manually. SpartanPlan never asks for, types, transmits, or stores passwords or authentication cookies. It never enrolls, drops, or swaps classes, and never clicks Finish Enrolling. Replacement sections still require a fresh approval.

Live Add-to-Cart clicks stay **disabled by default** (`SPARTAN_LIVE_CART=false`). Until university authorization verifies real MySJSU navigation, browser mode opens the portal after login and returns a guided summary listing each approved class as skipped rather than inventing unverified page selectors. Set `SPARTAN_LIVE_CART=true` only after those selectors are verified.

### Cart execution flow

1. Ranked schedules appear under **Schedules**. Select one.
2. Confirm the exact class numbers. Approve adding them to the shopping cart.
3. The coordinator sends a structured `place_cart` task (semester, class numbers, verified approval) to EnrollmentCartAgent.
4. Mock mode simulates the cart. Browser mode launches Playwright, waits for authentication, then either guides manual adds or (if live cart is enabled) uses provisional cart controls.
5. The agent returns a summary of **successful**, **failed**, and **skipped** additions. Nothing is enrolled.

## Data sources

| Source | Role |
| --- | --- |
| Sample / uploaded documents | Completed coursework, transfer credit, remaining requirements |
| Local CS catalog | Descriptions, units, prerequisites |
| Published SJSU class schedule (`SPARTAN_SCHEDULE=live`) | Class numbers, times, rooms, instructors, open seats for the chosen term; falls back to demo sections if fetch fails |
| Rate My Professors | Instructor scores shown on the desk (SJSU school search) |
| Optional LLM | Natural-language preference parsing, schedule explanations, and some free-form chat answers when `SPARTAN_LLM_API_KEY` or `OPENAI_API_KEY` is set; otherwise rule-based |

## Tests

```bash
python -m unittest discover -s tests/spartanplan -v
```

The tests cover document parsing (including unofficial transcripts), requirement matching, prerequisite validation, schedule conflicts, ranking, shopping-cart placement, routing, ASI:One chat commands and spoken replies, schedule feed, and Rate My Professors lookups. They do not need an API key or a browser.

## Configuration

SpartanPlan runs the demo with no keys. Copy `.env.example` for optional overrides:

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
| `SPARTAN_SCHEDULE` | `live` | `live` = published SJSU class schedule; `demo` = built-in sections |
| `SPARTAN_DATA_DIR` | `spartanplan/data` | Sessions and logs |
| `SPARTAN_LLM_API_KEY` | unset | Optional OpenAI-compatible key for preference language / explanations |
| `SPARTAN_LLM_BASE_URL` | `https://api.openai.com/v1` | Chat completions base URL |
| `SPARTAN_LLM_MODEL` | `gpt-4o-mini` | Model name |
| `SPARTAN_COORDINATOR_SEED` and the other `SPARTAN_*_SEED` values | local dev seeds | Stable agent addresses |

While `python agent.py` is running, open the Agentverse inspector link printed at startup, sign in, and choose **Connect** then **Mailbox**. Agent construction retries flaky Fetch testnet registration queries a few times before failing.

Logs are written to `spartanplan/data/logs/spartanplan.log`. A specialist that times out is retried, then the coordinator stops and reports that nothing was enrolled.
