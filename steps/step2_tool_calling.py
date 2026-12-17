# Step 2 - tool calling. The LLM decides which tool to use and what to pass in.
#
# The loop is written out by hand here so you can see each part:
#   1. send the question + the tool list (bind_tools) to the LLM
#   2. the LLM answers with a tool call (name + arguments) - or just text
#   3. we run the tool and send the result back as a ToolMessage
#   4. the LLM writes the final answer from the tool result
# In the next step LangGraph runs this loop for us.
#
# Needs LLM_PROVIDER=openai and OPENAI_API_KEY in .env. Makes a few cheap API calls.
#
#   python steps/step2_tool_calling.py

import json

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from app.agent.llm import get_llm
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.tools import TOOLS, run_tool
from app.common.constants import WRITE_TOOLS
from app.common.logging_config import setup_logging

QUESTIONS = [
    "How do I reset my VPN password?",
    "I'm EMP1024. What's the status of my laptop issue?",
    "Is email down right now?",
    "Hi! What can you help me with?",                              # no tool needed
    "I'm EMP1024 and my VPN won't connect. Please raise a ticket.",  # a write action
]

# WRITE_TOOLS (create_ticket, add_ticket_note) change data - we only show the call
# here; in the graph the user has to confirm first


def ask(llm, question):
    print("\n" + "=" * 70)
    print("USER:", question)

    messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage(question)]
    reply = llm.invoke(messages)

    if not reply.tool_calls:
        print("LLM decided no tool is needed.")
        print("ASSISTANT:", reply.content)
        return

    messages.append(reply)
    for call in reply.tool_calls:
        print(f"LLM chose tool: {call['name']}({json.dumps(call['args'])})")

        if call["name"] in WRITE_TOOLS:
            result = {"ok": False, "error": "Not executed in this demo - needs user confirmation first"}
        else:
            result = run_tool(call["name"], call["args"])
        print("Tool result ok:", result["ok"])

        messages.append(ToolMessage(content=json.dumps(result), tool_call_id=call["id"]))

    final = llm.invoke(messages)
    if final.tool_calls:
        # the LLM wants another tool - a single round can't handle that, the graph loop will
        print("LLM wants more tools:", [c["name"] for c in final.tool_calls], "(handled by the graph in step 3)")
    print("ASSISTANT:", final.content)


if __name__ == "__main__":
    setup_logging()
    llm = get_llm().bind_tools(TOOLS)
    for q in QUESTIONS:
        ask(llm, q)
