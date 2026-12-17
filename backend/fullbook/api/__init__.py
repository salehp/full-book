"""The HTTP API: typed REST endpoints under /api and one server-sent event stream.

Every response shape is a Pydantic model from `fullbook.domain.models`. The
routers hold no business rules: they call the agents, the stores and the
governance code, and turn the results into responses.
"""
