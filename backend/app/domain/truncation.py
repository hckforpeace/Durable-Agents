from app.domain.transcript import Transcript
from app.domain.types import Message, Role

# Two independent bounds on how much text the agent loop carries.
#
# carry_over_for_next_step: what crosses a step boundary. Mechanical on purpose — no model call,
# so it is deterministic, free, and safe to run inside workflow code. Anything larger than a
# closing statement belongs in a file, with the transcript carrying only the path.
#
# truncate_transcript: what protects a single step from a long tool loop. Tool results are the
# things that explode (a fetched page is tens of kilobytes), so they are dropped oldest-first and
# replaced with a marker rather than removed: the model APIs require every assistant tool_call to be
# answered by a tool message carrying its id, so deleting one orphans the call and the request is
# rejected. Keeping the message with placeholder content satisfies the pairing and still sheds the
# bytes.

CARRY_OVER_LIMIT = 4000
TRANSCRIPT_CHAR_LIMIT = 200_000
DROPPED_MARKER = "[earlier tool result dropped to stay within the context limit]"


def carry_over_for_next_step(transcript: Transcript, limit: int = CARRY_OVER_LIMIT) -> str:
    for message in reversed(transcript.messages):
        if message.role is Role.ASSISTANT and message.content.strip():
            text = message.content.strip()
            if len(text) <= limit:
                return text
            return text[:limit] + "\n[truncated]"
    return ""


def truncate_transcript(
    transcript: Transcript, limit: int = TRANSCRIPT_CHAR_LIMIT
) -> tuple[Transcript, int]:
    total = sum(len(m.content) for m in transcript.messages)
    if total <= limit:
        return transcript, 0

    messages = list(transcript.messages)
    dropped = 0
    for i, message in enumerate(messages):
        if total <= limit:
            break
        if message.role is not Role.TOOL or message.content == DROPPED_MARKER:
            continue
        total -= len(message.content) - len(DROPPED_MARKER)
        messages[i] = Message(
            role=Role.TOOL, content=DROPPED_MARKER, tool_call_id=message.tool_call_id
        )
        dropped += 1

    return Transcript(messages=messages), dropped
