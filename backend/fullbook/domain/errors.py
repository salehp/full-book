"""Errors that more than one layer needs to name."""

from __future__ import annotations

from typing import Literal

# How a tool call failed. The audit row and the API both report it.
#   tool               the tool ran and answered with an error, for example an unknown id
#   refused            the gateway refused the caller token
#   invalid_arguments  the arguments did not fit the tool's argument model; nothing was called
#   bad_result         the tool answered, but not in the shape the catalogue declares
#   timeout            no answer within the tool's timeout
#   unreachable        the gateway could not be reached
#   protocol           the gateway answered with an MCP protocol error
#   client             a fault on this side of the wire, reported with its type
#   not_implemented    a local tool that this caller was given no code for
FailureCause = Literal[
    "tool",
    "refused",
    "invalid_arguments",
    "bad_result",
    "timeout",
    "unreachable",
    "protocol",
    "client",
    "not_implemented",
]


class ToolCallError(Exception):
    """A tool call failed. `message` is plain English and `cause` says what kind of failure it was."""

    def __init__(self, domain: str, tool: str, message: str, cause: FailureCause = "tool") -> None:
        super().__init__(f"{domain}.{tool} failed: {message}")
        self.domain = domain
        self.tool = tool
        self.message = message
        self.cause: FailureCause = cause
