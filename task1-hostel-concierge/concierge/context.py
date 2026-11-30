from dataclasses import dataclass


@dataclass(frozen=True)
class GuestContext:
    """Who is logged in. Set by the app at login, passed to every agent and tool call.

    Agents receive it through LangGraph's runtime context, not through the prompt or
    tool arguments, so the model can't change it and typing "I'm in room 204" does nothing.
    """

    guest_id: str
    room: str
