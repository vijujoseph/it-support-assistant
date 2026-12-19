# Chat with the agent in the terminal.
#
#   python -m app.cli
#
# Commands:  /new    new conversation (still knows who you are)
#            /reset  new conversation and forget who you are
#            /state  what the agent remembers
#            /trace  turn the tool-call display on/off
#            /quit   exit
#
# Logs go to logs/app.log only, so they don't mix with the chat.

import json
import logging

from app.agent.llm import describe_llm
from app.agent.results import cited_articles, summarize_result
from app.agent.service import ChatService, new_thread_id
from app.common.config import ConfigError, settings
from app.common.constants import TOOL_LABELS, ConfirmAction, ToolName
from app.common.logging_config import setup_logging

log = logging.getLogger(__name__)

HELP = "Commands: /new  /reset  /state  /trace  /quit"


def print_result(result, show_trace):
    if show_trace:
        for i, event in enumerate(result.tool_events, 1):
            label = TOOL_LABELS.get(event.name, event.name)
            print(f"   {i}. {label} {json.dumps(event.args)} -> {summarize_result(event.name, event.result)}")
        print(f"   route: {' -> '.join(result.route)}")

    if result.answer:
        print(f"\nAssistant: {result.answer}\n")
        for a in cited_articles(result.answer, [(e.name, e.result) for e in result.tool_events]):
            print(f"   Source: {a['id']} - {a['title']} ({a['source']})")


def ask_confirmation(pending):
    draft = pending["draft"]
    if pending["tool"] == ToolName.ADD_TICKET_NOTE.value:
        print(f"\nAssistant: I'd like to add this to {draft['ticket_id']}:")
        keys = ("ticket_id", "note")
    else:
        print("\nAssistant: I'd like to create this ticket:")
        keys = ("employee_id", "category", "summary", "description", "priority")
    for key in keys:
        print(f"   {key:12} {draft[key] or '(none)'}")
    while True:
        answer = input("Go ahead? (yes/no): ").strip().lower()
        if answer in ("y", "yes"):
            return ConfirmAction.CONFIRM
        if answer in ("n", "no"):
            return ConfirmAction.CANCEL


def show_state(service, thread_id, known_employee):
    state = service.state(thread_id)
    carried = " (from an earlier conversation)" if known_employee and not state.get("employee_id") else ""
    print(f"   employee_id:    {state.get('employee_id') or known_employee}{carried}")
    print(f"   pending_action: {service.pending_action(thread_id)}")
    print(f"   messages:       {len(state.get('messages', []))}\n")


def main():
    setup_logging(console=False)
    try:
        service = ChatService()
    except ConfigError as e:
        print(f"Config problem: {e}")
        return

    thread_id = new_thread_id()
    employee_id = None  # kept across /new, cleared by /reset
    show_trace = True
    print(f"IT Support Assistant [{describe_llm()}] (conversation {thread_id}). {HELP}\n")

    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not text:
            continue
        if text == "/quit":
            break
        if text in ("/new", "/reset"):
            if text == "/reset":
                employee_id = None
            thread_id = new_thread_id()
            print(f"   New conversation {thread_id} (user: {employee_id or 'not identified'})\n")
            continue
        if text == "/trace":
            show_trace = not show_trace
            print(f"   Tool trace {'on' if show_trace else 'off'}\n")
            continue
        if text == "/state":
            show_state(service, thread_id, employee_id)
            continue
        if text.startswith("/"):
            print(f"   {HELP}\n")
            continue

        try:
            result = service.send(thread_id, text, employee_id=employee_id)
            print_result(result, show_trace)
            # the graph is paused on a ticket draft until the user answers
            while result.pending_action:
                action = ask_confirmation(result.pending_action)
                result = service.answer_confirmation(thread_id, action)
                print_result(result, show_trace)
            employee_id = service.state(thread_id).get("employee_id") or employee_id
        except (EOFError, KeyboardInterrupt):
            print()
            break
        except Exception as e:
            # e.g. OpenAI unreachable or bad key - keep the chat alive
            log.exception("Chat turn failed")
            print(f"\nAssistant: Sorry, something went wrong ({type(e).__name__}). "
                  f"Please try again, or contact {settings.support_email}. Details are in logs/app.log.\n")

    print("Bye!")


if __name__ == "__main__":
    main()
