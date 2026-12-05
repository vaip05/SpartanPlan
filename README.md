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
| EnrollmentCartAgent | Adds only the approved classes to the cart, then stops. |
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

**Mock mode** uses the demo catalog and a simulated shopping cart. It does not contact one.SJSU. Course numbers and titles follow the public SJSU Computer Science curriculum. Times, rooms, seats, and instructors are demo data.

**Browser mode** runs only after the student approves a class list. A visible browser opens at one.sjsu.edu. The student logs in, including any two-factor prompt. SpartanPlan never asks for or types a password, never solves a CAPTCHA, and never clicks Finish Enrolling. If the page is not the shopping cart, or the class number does not appear after Add to Cart, it stops. Install the optional browser package first:

```bash
pip install playwright
playwright install chromium
```

Then choose **Browser cart** in the form. The login profile stays in `spartanplan/data/browser-profile/` and is not committed.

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
| `SPARTAN_DATA_DIR` | `spartanplan/data` | Sessions, logs, and the browser profile |
| `SPARTAN_COORDINATOR_SEED` and the other `SPARTAN_*_SEED` values | local dev seeds | Stable agent addresses |

The coordinator speaks the Fetch.ai chat protocol, so ASI:One can message it after the mailbox is connected. While `python agent.py` is running, open the Agentverse inspector link printed at startup, sign in, and choose **Connect** then **Mailbox**. In ASI:One, mention `@spartanplan`. `plan demo` runs Maya Chen's plan. The web desk remains the full interface.

Logs are written to `spartanplan/data/logs/spartanplan.log`. A specialist that times out is retried, then the coordinator stops and reports that nothing was enrolled.
