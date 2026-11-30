# Design note - Sunrise Hostel Concierge

## 1. Why an orchestrator with two specialists, and not one agent?

Honestly, for six tools one agent would work - the course's single-agent helpdesk did fine with
a similar number. I split it because it buys me three things that are hard to get otherwise:

- **Least privilege.** The kitchen agent physically has no checkout tool. With one agent, "don't
  check the guest out while ordering food" is a prompt rule; here it's not possible.
- **Smaller jobs, smaller prompts.** Each specialist only reads its own rules (checkout window,
  stock, allergens). The orchestrator only decides *who* should answer and writes the reply.
- **Room to grow.** A housekeeping or tours specialist is one more tool on the orchestrator, not
  a rewrite of a prompt that already does everything.

The cost is latency (two LLM hops) and the orchestrator has to write complete instructions,
because specialists never see the chat. R5 shows both working together: one turn, two
delegations, one merged answer.

Delegation happens in `specialist_as_tool()` (`concierge/orchestrator.py`). Each specialist is
wrapped as a normal LangChain tool whose only argument is the instruction text; calling it runs
the whole specialist agent with the same `GuestContext`. The orchestrator itself has no hostel
tools at all.

## 2. How approval and tool access are enforced in code

- **Tool access:** `config/policy.json` has an allow-list per specialist. `select_tools()` picks
  exactly those tools from the MCP server, and `build_specialist()` refuses to build if it is
  handed anything else. Tests cover Kitchen-gets-Booking-tool and the reverse.
- **Approval:** the same file lists which tools pause. Those names go into LangChain's
  `HumanInTheLoopMiddleware`, which interrupts *after the model asks for the tool and before it
  runs*. Because the specialist runs inside the orchestrator's graph (it has no checkpointer of
  its own), the interrupt pauses the orchestrator's thread. `ConciergeSession` then refuses new
  messages until the guest approves or rejects, and resumes the same thread with the decision.
  The approval card text is built from the real tool arguments, not from what the model says.
- **Identity:** guest id and room live in `GuestContext`, set at login. The MCP client sends them
  as headers on every call; no tool has a guest/room parameter, and any such argument the model
  invents is dropped and logged. The server checks the room asked for against the header room,
  which is how R6 gets blocked.
- **Business rules** (closed, out of stock, wrong booking status) are checked on the server again
  at execution time, even if the model skipped its own checks.

Why the system prompt isn't enough: a prompt is a request, not a guarantee. The model can
misread it, skip a step, be talked out of it by the guest ("my manager already approved this"),
or be steered by text inside a tool result. Code doesn't negotiate. I still keep the rules in
the prompts, but only so the agent behaves nicely (asks first, explains refusals) - safety comes
from the middleware and the server.

## 3. How I tested the hard cases

Two layers:

1. **Offline pytest suite (32 tests, no API key).** A scripted fake model plays each agent and a
   real MCP server runs in a background thread on a temp copy of the data with a frozen clock.
   This checks the code paths deterministically: approval pauses and blocks new messages,
   reject places nothing, approve places exactly one order (idempotency key on resume),
   allow-lists, room 204 refused, smuggled `room` arg dropped, tool loops and model-call loops
   stopped, memory kept across turns, and every store rule (closed, out of stock, not found,
   check-in/checkout that doesn't fit).
2. **Real model runs.** `scripts/run_reference_prompts.py` runs R1-R7 plus eight extra cases
   (kitchen closed at 16:00, fruit bowl out of stock, unknown guest, rejected order, vague
   requests, check-in while already checked in, "check 5 times" loop, order to room 204) and
   saves full traces in `traces/`. I read through each trace to confirm the right specialist was
   called, tool results matched the answer, and nothing was claimed that didn't happen.
