"""The agent layer: three LangGraph graphs and the code around them.

- plan_graph/       builds one household's plan, pauses for the advisor, releases on approval
- insight_graph.py  scans the uncovered book for signals and writes the insight cards
- ask_graph.py      answers the advisor's questions with cited records, read only

Every tool call goes through `fullbook.tools.executor.ToolExecutor`. Every control
is a call to `fullbook.governance.policy.decide`. Nothing here talks to a
gateway or a database directly.
"""
