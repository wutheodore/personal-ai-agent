from typing import Literal

from pydantic import BaseModel, Field, ConfigDict


# ==========================================
# BASE REQUEST MODEL
# ==========================================

class StrictRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )


# ==========================================
# CHAT REQUEST
# ==========================================

class ChatRequest(StrictRequest):

    message: str = Field(
        min_length=1,
        max_length=2000,
    )


# ==========================================
# COMMAND REQUEST
# ==========================================

class CommandRequest(StrictRequest):

    command: str = Field(
        min_length=1,
        max_length=2000,
    )


# ==========================================
# APPROVAL REQUEST
# ==========================================

class ApprovalRequest(StrictRequest):

    kind: Literal["execution", "edit"]

    approval_id: str = Field(
        pattern=r"^[a-f0-9]{8}$",
    )


# ==========================================
# MEMORY REQUEST
# ==========================================

class MemoryRequest(StrictRequest):

    note: str = Field(
        min_length=1,
        max_length=250,
    )


# ==========================================
# AGENT RESPONSE
# ==========================================

class AgentResponse(BaseModel):

    reply: str

    state: dict