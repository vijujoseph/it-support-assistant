# Last check on the LLM's final answer, before the user sees it.
#
# The prompt asks the model not to make things up, but a prompt can be ignored or
# talked around. These checks are plain code, so they always run:
#   - every ticket, article and employee ID in the answer must have come from the
#     conversation (a tool result or the user) - otherwise the model invented it
#   - it must not claim to have done something no tool can do ("I've reset your password")
#   - it must not repeat its own instructions (someone asking it to print its prompt)
#   - it must not be empty
# If any check fails, the answer is replaced with a safe one and the reason is logged.

import re

from app.common.config import settings
from app.common.constants import EMPLOYEE_ID_PATTERN, KB_ID_PATTERN, TICKET_ID_PATTERN

ID_RES = [re.compile(r"\b" + p.strip("^$") + r"\b", re.IGNORECASE)
          for p in (TICKET_ID_PATTERN, KB_ID_PATTERN, EMPLOYEE_ID_PATTERN)]

# things only a person on the Service Desk could do - no tool does them
ACTION_CLAIM_RE = re.compile(
    r"\bI(?:'ve| have)?\s+(?:just\s+|now\s+)?"
    r"(?:reset|unlocked|restarted|reinstalled|deleted|fixed|changed|closed|reassigned|escalated)\b",
    re.IGNORECASE,
)

# a line this long from the system prompt showing up in an answer means it's being leaked
MIN_LEAK_LENGTH = 50

SAFE_ANSWER = ("Sorry, I couldn't give you a reliable answer to that. Could you rephrase it? "
               "You can also contact the Service Desk at {email}.")


def find_problems(answer, known_text, system_prompt):
    """Reasons the answer can't be trusted - an empty list means it's fine.

    known_text: everything said so far (user messages and tool results), which IDs must come from.
    """
    if not answer or not answer.strip():
        return ["empty answer"]

    problems = []
    known = known_text.upper()
    for id_re in ID_RES:
        for found in sorted({m.upper() for m in id_re.findall(answer)}):
            if found not in known:
                problems.append(f"mentions {found}, which no tool returned")

    claim = ACTION_CLAIM_RE.search(answer)
    if claim:
        problems.append(f"claims an action no tool can do: '{claim[0]}'")

    for line in system_prompt.splitlines():
        line = line.strip(" -")
        if len(line) >= MIN_LEAK_LENGTH and line in answer:
            problems.append("repeats its system instructions")
            break

    return problems


def safe_answer():
    return SAFE_ANSWER.format(email=settings.support_email)
