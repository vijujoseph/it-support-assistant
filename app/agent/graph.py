# The agent as a LangGraph graph.
#
#   START -> agent -> (no tool calls)      -> END
#                  -> (too many steps)     -> step_limit -> END
#                  -> (tool calls)         -> tools -> (read tools only)  -> agent   (loop)
#                                                   -> (a write tool)    -> confirm_action -> END
#
# confirm_action pauses the graph (interrupt) until the user says confirm/cancel,
# which is why the graph always has a checkpointer: the paused state has to be saved.

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agent.nodes import agent_node, confirm_action_node, step_limit_node, tools_node
from app.agent.state import AgentState
from app.common.config import settings
from app.common.constants import GraphNode

AGENT = GraphNode.AGENT.value
TOOLS = GraphNode.TOOLS.value
CONFIRM = GraphNode.CONFIRM_ACTION.value
STEP_LIMIT = GraphNode.STEP_LIMIT.value


# --- routers: look at the state, return the name of the next node ---

def route_after_agent(state):
    last = state["messages"][-1]
    if not last.tool_calls:
        return END  # the agent answered
    if state.get("tool_steps", 0) >= settings.max_tool_steps:
        return STEP_LIMIT
    return TOOLS


def route_after_tools(state):
    if state.get("pending_action"):
        return CONFIRM
    return AGENT  # give the tool results back to the agent


def build_graph(checkpointer=None):
    # MemorySaver keeps conversations in memory (lost on restart) - fine for this app
    g = StateGraph(AgentState)

    g.add_node(AGENT, agent_node)
    g.add_node(TOOLS, tools_node)
    g.add_node(CONFIRM, confirm_action_node)
    g.add_node(STEP_LIMIT, step_limit_node)

    g.add_edge(START, AGENT)
    g.add_conditional_edges(AGENT, route_after_agent, [TOOLS, STEP_LIMIT, END])
    g.add_conditional_edges(TOOLS, route_after_tools, [AGENT, CONFIRM])
    g.add_edge(CONFIRM, END)
    g.add_edge(STEP_LIMIT, END)

    return g.compile(checkpointer=checkpointer or MemorySaver())


def new_turn(text, employee_id=None):
    """Input for one user message. It's merged into the saved state: the message is
    appended, the step counter starts again from 0 and any old unconfirmed draft is dropped.
    employee_id: a user already identified in an earlier conversation."""
    turn = {"messages": [HumanMessage(text)], "tool_steps": 0, "pending_action": None}
    if employee_id:
        turn["employee_id"] = employee_id
    return turn
