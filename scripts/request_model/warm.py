"""Print the two prompts that the model reads before its first request (see README.md)."""
import json
import sys
from datetime import UTC, datetime

from solaceo_autonomous.request_reader import Act, Vocabulary
from solaceo_autonomous.request_rephraser import prompt, table

vocab = Vocabulary(things={"door": ("door",)}, places={}, acts=(Act("open_door", ("open",), "door"),), messages=False, audience=())
known = table("Open the door.", vocab, datetime(2026, 1, 1, tzinfo=UTC))
json.dump([{**prompt("Open the door.", vocab, known, second), "max_tokens": 1} for second in (False, True)], sys.stdout, indent=1)
