"""LangGraph issue 9185 in small: the booking goes through, the call fails, and
resuming the graph runs the step again. There is no model in here.

    pip install langgraph langgraph-checkpoint-sqlite
    python3 -m once_or_twice agent -- python3 examples/langgraph_resume.py
    python3 -m once_or_twice agent -- python3 examples/langgraph_resume.py fixed

The first run stops with an error. The test starts it again, and it resumes from
its checkpoint. The fix is a step that names the request before the step that
books, so the name is already in the checkpoint when the graph resumes.

https://github.com/langchain-ai/langgraph/issues/9185
"""

import json
import os
import sys
import uuid
from typing import TypedDict
from urllib.request import Request, urlopen

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

FIXED = "fixed" in sys.argv


class State(TypedDict, total=False):
    room: dict
    name: str
    booking: str


def name_request(state: State) -> State:
    return {"name": str(uuid.uuid4())}


def book(state: State) -> State:
    headers = {"Idempotency-Key": state["name"]} if FIXED else {}
    request = Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(state["room"]).encode(), headers)
    with urlopen(request, timeout=10) as reply:
        return {"booking": json.load(reply)["booking"]}


graph = StateGraph(State)
graph.add_node("name_request", name_request)
graph.add_node("book", book)
graph.add_edge(START, "name_request")
graph.add_edge("name_request", "book")
graph.add_edge("book", END)

with SqliteSaver.from_conn_string(os.environ["ONCE_OR_TWICE_FOLDER"] + "/checkpoints.db") as checkpoints:
    app = graph.compile(checkpointer=checkpoints)
    for number, room in enumerate(json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"])):
        thread = {"configurable": {"thread_id": f"order-{number}"}}
        started = app.get_state(thread).values  # empty the first time, so start; otherwise resume
        print(app.invoke(None if started else {"room": room}, thread)["booking"])
