"""The research-gap conversation: a thread in a project where the user and the AI discuss possible gaps in chosen papers.

An assistant turn has three parts, which a client should show differently:
  message    conversation (framing, a reply to the user). NOT evidence: it is not checked for meaning, and any number in it
             that does not appear in a checked quote is removed by the code.
  points     statements about the papers, each citing and quoting them, checked exactly like a cited answer (quotes, numbers,
             aims, and the second-pass checker). Possible gaps are kind "inference".
  questions  up to three questions the AI asks the user, to steer the discussion.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.synthesis import Claim

START_COMMAND = "/research-gap"


class GapStart(BaseModel):
    entry_ids: list[int] | None = Field(default=None, max_length=8)  # saved papers to discuss; default: the project's papers
    message: str = Field(default=START_COMMAND, max_length=4000)  # "/research-gap", or a first question in the user's words

    model_config = {"str_strip_whitespace": True}


class GapMessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)

    model_config = {"str_strip_whitespace": True}


class GapTurn(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str  # the user's words, or the assistant's conversational message (not evidence)
    points: list[Claim] = Field(default_factory=list)  # assistant only: checked statements
    questions: list[str] = Field(default_factory=list)  # assistant only
    status: Literal["answered", "insufficient_evidence", "unavailable"] | None = None  # assistant only
    reasons: list[str] = Field(default_factory=list)  # assistant only, written by the code
    created_at: str


class GapThread(BaseModel):
    id: int
    project_id: int
    title: str
    entry_ids: list[int]  # the saved papers under discussion
    created_at: str
    updated_at: str
    messages: list[GapTurn] = Field(default_factory=list)
