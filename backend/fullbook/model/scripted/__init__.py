"""ScriptedChatModel: a deterministic stand-in for a chat model.

It implements the LangChain chat-model interface, so it drives the same loops,
through the same tools and the same policy, as a real model. It needs no key and
no network. It keeps no state: every reply is worked out from the conversation
it is given. Plans it writes are labelled "scripted model" in the app.

The role comes from the first line of the system message: "ROLE: planner",
"ROLE: checker", "ROLE: ask" or "ROLE: insight". There is one module for each
role, so the script of one role can be read without the others:

- chat_model.py    the LangChain chat model: reads the role and hands over to its script
- conversation.py  reading the conversation so far, and building a reply
- planner.py       the planner's script, with the one deliberate fault for the demo
- checker.py       the checker's script
- insight.py       the insight writer's script
- ask.py           the Ask agent's script
"""

from .ask import CAN_ANSWER
from .chat_model import SCRIPTED_MODEL_NAME, ScriptedChatModel

__all__ = ["CAN_ANSWER", "SCRIPTED_MODEL_NAME", "ScriptedChatModel"]
