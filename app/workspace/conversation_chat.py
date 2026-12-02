from contextlib import closing

from app.core.streaming import StreamingEngine

from app.workspace.conversation_store import (
    ConversationArchived,
)


MAX_HISTORY_TURNS = 5

MAX_CONTEXT_CHARS = 3200

MAX_HISTORY_USER_CHARS = 500

MAX_HISTORY_ASSISTANT_CHARS = 800

MAX_REPLY_CHARS = 200000


SYSTEM_PROMPT = (
    "You are a helpful personal local AI assistant. "
    "Use the provided conversation history when relevant. "
    "Do not invent facts about previous conversations. "
    "If information is missing, say that you do not know. "
    "You cannot execute tools or modify files in this mode."
)


class ConversationInferenceError(Exception):
    pass


def validate_message(message):

    if not isinstance(message, str):
        raise ValueError("Invalid message.")

    message = message.strip()

    if not 1 <= len(message) <= 2000:
        raise ValueError(
            "Message must contain 1 to 2000 characters."
        )

    if message.startswith("/"):
        raise ValueError(
            "Commands are not supported in conversation chat."
        )

    return message


def shorten(text, maximum):

    if len(text) <= maximum:
        return text

    marker = " [truncated]"

    return text[:maximum - len(marker)] + marker


def build_context(turns, message):

    message = validate_message(message)

    selected = []

    remaining = max(
        0,
        MAX_CONTEXT_CHARS - len(message),
    )

    # Prioritize the newest conversation turns.

    for turn in reversed(
        turns[-MAX_HISTORY_TURNS:]
    ):

        user_text = shorten(
            turn["user_text"],
            MAX_HISTORY_USER_CHARS,
        )

        assistant_text = shorten(
            turn["assistant_text"],
            MAX_HISTORY_ASSISTANT_CHARS,
        )

        required = (
            len(user_text)
            + len(assistant_text)
        )

        if required > remaining:
            break

        selected.append((
            user_text,
            assistant_text,
        ))

        remaining -= required

    messages = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT,
        }
    ]

    # Restore chronological order.

    for user_text, assistant_text in reversed(selected):

        messages.extend([
            {
                "role": "user",
                "content": user_text,
            },
            {
                "role": "assistant",
                "content": assistant_text,
            },
        ])

    messages.append({
        "role": "user",
        "content": message,
    })

    return messages


def generate_reply(
    messages,
    engine_factory=StreamingEngine,
):

    chunks = []

    total_chars = 0

    completed = False

    try:

        engine = engine_factory()

        with closing(
            engine.stream_chat(messages)
        ) as stream:

            for event in stream:

                event_type = event.get("type")

                if event_type == "delta":

                    text = event.get("text")

                    if not isinstance(text, str):

                        raise ConversationInferenceError(
                            "Invalid model output."
                        )

                    total_chars += len(text)

                    if total_chars > MAX_REPLY_CHARS:

                        raise ConversationInferenceError(
                            "Model output exceeded limit."
                        )

                    chunks.append(text)

                elif event_type == "done":

                    completed = True

                    break

                else:

                    raise ConversationInferenceError(
                        "Unexpected model event."
                    )

    except ConversationInferenceError:

        raise

    except Exception as error:

        raise ConversationInferenceError(
            "Unable to complete model generation."
        ) from error

    if not completed:

        raise ConversationInferenceError(
            "Model generation ended before completion."
        )

    reply = "".join(chunks).strip()

    if not reply:

        raise ConversationInferenceError(
            "Model returned an empty response."
        )

    return reply


def chat_in_conversation(
    store,
    conversation_id,
    message,
    engine_factory=StreamingEngine,
):

    message = validate_message(message)

    # Load only the selected conversation.

    snapshot = store.get(
        conversation_id,
        limit=MAX_HISTORY_TURNS,
    )

    conversation = snapshot["conversation"]

    if conversation["archived"]:

        raise ConversationArchived()

    context = build_context(
        snapshot["turns"],
        message,
    )

    # No database transaction is held open
    # during model generation.

    reply = generate_reply(
        context,
        engine_factory=engine_factory,
    )

    # Save only a completed user-assistant turn.
    # The store also rechecks archive status.

    saved = store.append_turn(
        conversation_id,
        message,
        reply,
    )

    return {
        "conversation_id": conversation_id,

        "reply": reply,

        "turn": {
            **saved,
            "user_text": message,
            "assistant_text": reply,
        },
    }