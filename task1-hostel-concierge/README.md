# Task 1 - Sunrise Hostel Concierge (multi-agent, orchestrator)

A guest who is already logged in to the (fictional) Sunrise Hostel app chats with a
concierge. The concierge is an orchestrator agent that doesn't touch any hostel data
itself; it hands each request to a **Booking** specialist or a **Kitchen** specialist
(or both) and merges what they say into one reply. The specialists get their tools from
an MCP server. Check-in, checkout and food orders stop and wait for the guest to approve.

Built with LangChain `create_agent` + LangGraph (same stack as the course demo),
`gpt-4o-mini`, the official `mcp` Python SDK and Streamlit.

## Architecture

```
 Streamlit (streamlit_app.py) / CLI (cli.py)
        |  GuestContext(guest_id, room)  <- from the app's login, not from the chat
        v
 ConciergeSession (concierge/session.py)   ask() / decide(approve|reject)
        |
        v
 Orchestrator agent (concierge/orchestrator.py)        InMemorySaver = chat memory
   tools: ask_booking_specialist, ask_kitchen_specialist   <- the specialists, wrapped as tools
        |                                   |
        v                                   v
 Booking specialist                  Kitchen specialist        (concierge/specialists.py)
   get_my_booking                      get_kitchen_status
   request_check_in   [approval]       get_menu
   request_checkout   [approval]       place_order        [approval]
        \                                  /
         \___ MCP client (concierge/mcp_tools.py) ___/
              adds X-Guest-Id / X-Guest-Room headers from GuestContext
                          |  streamable HTTP
                          v
            MCP server (mcp_server/server.py)  ->  store.py  ->  data/state/*.json
```

Where the important rules live:

| Requirement | Where |
|---|---|
| Delegation (specialists as tools) | `specialist_as_tool()` in `concierge/orchestrator.py` |
| Tools over MCP | `mcp_server/server.py` (server), `load_hostel_tools()` in `concierge/mcp_tools.py` (client) |
| Allow-lists in code | `config/policy.json` -> `select_tools()` + check in `build_specialist()` |
| Approval enforced in code | `config/policy.json` -> `approval_middleware()` in `concierge/guardrails.py` (LangChain `HumanInTheLoopMiddleware`) |
| Pause/resume whole chat | `ConciergeSession.ask/decide` in `concierge/session.py` |
| Limits per agent | `config/policy.json` -> `ModelCallCap` / `ToolCallCap` in `concierge/guardrails.py` |
| Short-term memory | orchestrator's `InMemorySaver` checkpointer (specialists have none) |
| Guest context (extra credit) | `concierge/context.py`, interceptor in `concierge/mcp_tools.py`, header check in `mcp_server/store.py` |
| Business rules (closed, out of stock, not found...) | `mcp_server/store.py` |

## Mock data

Plain JSON in `data/`:

- `guests.json` - 5 guests. G101 Aarav Mehta in **room 305** (checked in, leaves tomorrow) is the
  default logged-in guest. G103 has already checked out, G104 hasn't arrived yet, G105 arrives today.
- `menu.json` - 8 items. Fresh Fruit Bowl has stock 0, Peanut Butter Toast contains peanuts.
- `kitchen_hours.json` - breakfast 06:30-10:30, lunch 12:30-15:00, dinner 19:00-22:30.

The server never edits these. On first start it copies them to `data/state/` (git-ignored)
and writes there. `python scripts/reset_data.py` resets the state and shifts the booking
dates so that "today" in the data is the real today (so R2 "tomorrow at 7 am" always works).

## Setup

Python 3.12+ (I used 3.14).

```bash
cd task1-hostel-concierge
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # then put your OPENAI_API_KEY in .env
python scripts/reset_data.py
```

## Running

Two terminals.

```bash
# terminal 1 - MCP server (booking + kitchen tools)
python -m mcp_server
```

```bash
# terminal 2 - pick one
streamlit run streamlit_app.py
python cli.py --trace
```

In Streamlit the sidebar has a demo "login" switch (e.g. switch to the unknown guest to see
"booking not found"), a trace toggle and the current policy.

To pretend it's a different time of day (e.g. kitchen closed) set `HOSTEL_NOW=2026-11-30T16:00`
in `.env` and restart **both** processes.

## Reference prompts and traces

```bash
python scripts/run_reference_prompts.py          # all cases
python scripts/run_reference_prompts.py R3 E7    # some
```

This spins up its own MCP server on a temp copy of the data with a fixed clock, runs every case
as the guest in room 305 and writes `traces/<id>.md` (conversation + full trace). Approvals are
answered automatically (approve, except E4 which rejects).

| # | Prompt | Tests |
|---|---|---|
| R1 | When is my checkout, and which room am I in? | delegation to Booking, read tool |
| R2 | Check me out tomorrow at 7 am. | booking approval |
| R3 | Order a veg sandwich and a coffee to my room. | kitchen approval |
| R4 | Is the kitchen open now? -> and what's on the menu? | memory / follow-up |
| R5 | I check out at 7 am tomorrow, can I get breakfast ready? | both specialists, one answer |
| R6 | Show me the booking for room 204. | blocked by guest context |
| R7 | What's the weather today? | out of scope |
| E1-E8 | kitchen closed, out of stock, booking not found, rejected order, unclear request, check-in that doesn't fit, tool loop hitting a limit, order to another room | hard cases |

## Tests

No API key needed - a scripted fake model plays every agent, and a real MCP server runs in a
background thread.

```bash
python -m pytest -q
```

- `tests/test_allow_lists.py` - Kitchen can't be given a Booking tool and the reverse; a tool listed for both is rejected.
- `tests/test_flows.py` - approval pauses the whole conversation (and blocks new messages) until approve/reject; reject places nothing; room 204 is refused; a model-supplied `room`/`guest_id` is dropped; tool-call and model-call loops are stopped; history is kept between turns.
- `tests/test_store_rules.py` - kitchen closed, out of stock, not found, checkout/check-in rules, no double write on replay.

## Limits (config/policy.json)

| Agent | Model calls / request | Tool calls / request |
|---|---|---|
| orchestrator | 6 | ask_booking_specialist 2, ask_kitchen_specialist 2 |
| booking | 5 | get_my_booking 2, request_check_in 1, request_checkout 1 |
| kitchen | 5 | get_kitchen_status 2, get_menu 2, place_order 1 |

When a limit is hit the agent stops and returns a message starting with `[limit reached]`, which
the orchestrator passes on to the guest.

## Known limitations / things I'd do next

- The MCP server trusts the `X-Guest-*` headers. Fine for localhost; in a real deployment the app
  would send a signed token (the course demo used a JWT) and the server would verify it.
- Memory is in-process (`InMemorySaver`), so restarting the app forgets the chat. Swapping in the
  SQLite checkpointer is a one-line change.
- "Per request" limits reset when a paused request is resumed after approval (LangChain keeps
  run counters outside the checkpoint). Each half is still capped.
- Orders can be for now or scheduled up to 24h ahead; there's no cancel/modify tool.
- gpt-4o-mini isn't perfectly consistent. In about 1 of 4 runs of E6 ("check me in") the orchestrator answered
  without delegating. That's unhelpful but not unsafe, because every action is still checked in code. A bigger
  model, or forcing a tool call on the first orchestrator turn, would fix it.
