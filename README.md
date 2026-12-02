# NAGP Agentic-AI Assignment (Band 3.2+)

| Task | Folder | What it is |
|---|---|---|
| 1 | [task1-hostel-concierge](task1-hostel-concierge/) | Multi-agent hostel concierge: an orchestrator delegates to Booking and Kitchen specialists whose tools are served over MCP. Approvals, call limits and tool allow-lists are enforced in code. LangChain + LangGraph, Streamlit UI. |
| 2 | [task2-incident-router](task2-incident-router/) | n8n workflow that tells the front desk which team owns a production incident and what to do first. It uses Google Sheets tools, redaction, output checks with bounded retry, and validation. |

Each folder has its own README with setup, how to run it, and test results.

- Task 1 deliverables:
  - [design note](task1-hostel-concierge/DESIGN_NOTE.md)
  - [traces for R1-R7 and extra cases](task1-hostel-concierge/traces/)
- Task 2 deliverables:
  - [workflow JSON export](task2-incident-router/workflow/shopnow_incident_router.json)
  - [scenario results](task2-incident-router/results/)
