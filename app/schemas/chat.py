from pydantic import BaseModel, Field

from app.common.constants import MAX_MESSAGE_CHARS, ConfirmAction


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    thread_id: str | None = Field(None, description="Leave empty to start a new conversation")


class ConfirmRequest(BaseModel):
    action: ConfirmAction


class ToolEventOut(BaseModel):
    name: str
    args: dict
    result: dict


class ChatResponse(BaseModel):
    thread_id: str
    answer: str | None
    pending_action: dict | None = Field(None, description="{tool, draft} waiting for a yes/no - call /chat/{thread_id}/confirm")
    route: list[str]
    tool_events: list[ToolEventOut]
