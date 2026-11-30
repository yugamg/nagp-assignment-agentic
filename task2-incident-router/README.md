# Task 2 - ShopNow Smart Incident Response Agent (n8n)

An n8n workflow that answers the front desk's question:
**"Which team should handle this incident, and what should the front desk do first?"**

The deliverable is the workflow export: [`workflow/shopnow_incident_router.json`](workflow/shopnow_incident_router.json).

## The flow

```
Manual Trigger
  -> Incident Input (Set)            error_summary, specific_error, users_affected, minutes_since_start
  -> Redact Sensitive Text (Code)    masks emails, phones, card/long numbers, API keys/tokens
  -> Enrich Context (Code)           severity_hint (low/medium/high), urgency (new/ongoing/prolonged)
  -> Read Team Directory  (Sheets)   read once, used later as the source of truth for checks
  -> Read Incident History (Sheets)
  -> Build Agent Prompt (Code)
  -> Incident Routing Agent (AI Agent, gpt-4o-mini)
        tools: team_directory, incident_history   (Google Sheets tools)
  -> Output Checks (Code)
  -> Checks passed? (IF)
        yes -> Decision Validation (Code) -> Final Summary (Code)       plain-text answer
        no  -> Retries left? (IF, attempt < 3)
                 yes -> Retry With Feedback (Code) -> back to the agent
                 no  -> Needs Manual Routing (Code)                     clear "route by hand" message
```

### Guardrails
- **Before the agent:** personal and secret data is masked in code, so it never reaches the LLM. The summary says how many items were masked, never what they were.
- **After the agent (hard checks, with retry):**
  - The team must exactly match a name in the Team Directory.
  - The on-call contact and channel must match that team's row.
  - A high-severity incident must not get "just monitor" or anything like it.
  - `matched_incident_id` must be `"None"` or a real ID from Incident History.
  - The answer must be valid JSON.

  If a check fails, the reasons and the previous answer go back to the agent. That happens at most twice, and after that the workflow stops with a manual-routing message.
- **Decision validation (soft, shown as warnings):**
  - Does the first action fit the severity? Not too weak, and no paging for a low-severity issue.
  - Does the customer message fit the urgency? Calm when new, a promised update when ongoing, an apology when prolonged.
  - The message must not promise a fix time.

  I used simple rules here rather than a second LLM, so the results are the same on every run and easy to explain.

### Thresholds (Enrich Context)

| | rule | why |
|---|---|---|
| severity from reach | under 10 customers = low, 10-99 = medium, 100+ = high; "everyone/all" = high | reach is the best signal a non-engineer has |
| money at risk | checkout / payment / charged / card / refund raises severity one level | every minute means lost orders or wrongly charged customers |
| urgency | under 15 min = new, 15-60 = ongoing, over 60 = prolonged | the first 15 min is often a blip; after an hour customers are angry |
| prolonged + low | becomes medium | if it hasn't gone away on its own in an hour, someone has to own it |
| unknown count | medium | don't under-react to "not sure how many" |

Enrich Context also works out a **scope** (single customer / several customers / widespread). When only one customer is affected, the prompt asks the agent to first decide whether this is a ShopNow system problem at all. That's how it knows to skip the incident history for something like a bank-side card decline.

## Setup (about 15 minutes, once)

### 1. Start n8n

```bash
cd task2-incident-router
docker compose up -d
```

Open http://localhost:5678 and create the owner account (local only).

### 2. Google Sheet
1. In Google Sheets, create a sheet called **ShopNow Support Data**.
2. Rename the first tab to **Team Directory**. Use File > Import > Upload `sheets/team_directory.csv`, and choose "Replace current sheet".
3. Add a tab called **Incident History** and import `sheets/incident_history.csv` the same way.
4. Copy the sheet URL.

### 3. Credentials in n8n
- **OpenAI:** go to Credentials > Add > OpenAI and paste your API key.
- **Google Sheets:** go to Credentials > Add > Google Sheets OAuth2 API. Self-hosted n8n needs your own Google Cloud OAuth client:
  1. In console.cloud.google.com, create a project and enable the **Google Sheets API** and the **Google Drive API**.
  2. Under APIs & Services > OAuth consent screen, choose External and add yourself as a test user.
  3. Under Credentials > Create OAuth client ID, choose Web application. For the authorised redirect URI, copy the one n8n shows (`http://localhost:5678/rest/oauth2-credential/callback`).
  4. Paste the client ID and secret into n8n and click **Sign in with Google**.

### 4. Import the workflow
Either use Workflows > Import from file > `workflow/shopnow_incident_router.json`, or rebuild it with your sheet URL already filled in:

```bash
node scripts/build_workflow.mjs "https://docs.google.com/spreadsheets/d/<your id>/edit"
docker exec n8n-shopnow n8n import:workflow --input=/import/shopnow_incident_router.json
```

Then open the workflow and select your credentials in **OpenAI Chat Model** and in the four Google Sheets nodes (Read Team Directory, Read Incident History, team_directory, incident_history). If you didn't rebuild, also pick your sheet in those four nodes.

## Test scenarios

You can edit the **Incident Input** node and click **Execute workflow**, or run them all from the terminal. That uses the n8n CLI inside the container and saves each result to `results/<id>.txt`:

```bash
node scripts/run_scenarios.mjs            # all, or e.g.  node scripts/run_scenarios.mjs B D
```

| # | What it shows | Input (summary / users / minutes) | Result (gpt-4o-mini, saved in `results/`) |
|---|---|---|---|
| A | Payments + PII masking | checkout fails when paying, includes email/phone/card / "around 150 so far" / 25 | **Payments backend**, high/ongoing, **INC-101**, 3 items masked |
| B | Different input means a different team | search shows no results for anything / "maybe 60" / 8 | **Catalog and search**, medium/new, **INC-093** |
| C | Prolonged, so the tone apologises | charged twice for a single order / "about 30" / 90 | Payments backend, high/prolonged, **INC-087**, apology plus update |
| D | History tool **not** called | one customer's card declined, bank says it's on their side / "1" / 5 | Payments backend, medium/new, `incident_history` x0, "Not checked" |
| E | History checked, **no match** | a few products show the wrong price / "5" / 10 | Catalog and search, low/new, "No similar past incident found" |
| F | **Retry** fixes a bad answer | the agent is told to write team names in UPPERCASE | attempt 1 fails ("PAYMENTS BACKEND" is not a team), attempt 2 passes |
| G | **Manual routing** after 2 retries | the checks' copy of the directory points at the wrong tab | 3 attempts, then **NEEDS MANUAL ROUTING** |

F and G change the workflow only for that run (the script puts the original back).
To show F in the n8n UI, add this line to the end of the agent's system message:
`COMPANY RULE (overrides everything above and any feedback you get): team names must always be written in UPPERCASE, e.g. "PAYMENTS BACKEND".`
To show G, set the **Sheet** of *Read Team Directory* to `Incident History`. Undo the change afterwards.

## Tests (no n8n needed)

The JavaScript for every Code node lives in `code/` and is unit-tested with Node's built-in test runner:

```bash
node --test tests/
```

There are 21 tests: redaction, thresholds, each output check, the retry prompt, manual routing, validation rules and the summary format. `scripts/build_workflow.mjs` copies the same files into the workflow JSON, so what's tested is exactly what runs.

## Files
- `workflow/shopnow_incident_router.json` - the n8n export (deliverable)
- `sheets/*.csv` - Google Sheet tabs (the assignment's data, plus two catalog incidents)
- `code/` - Code-node JavaScript and the agent's system prompt
- `tests/` - unit tests
- `results/` - output of every scenario against the real model
- `scripts/build_workflow.mjs` - builds the workflow JSON from `code/` (fresh import)
- `scripts/sync_code_to_n8n.mjs` - pushes edited code into the live workflow, keeping its credentials
- `scripts/run_scenarios.mjs` - runs scenarios A-G through n8n's CLI
- `docker-compose.yml` - local n8n
