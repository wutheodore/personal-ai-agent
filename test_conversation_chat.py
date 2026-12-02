import tempfile
import unittest

from pathlib import Path

from app.workspace.conversation_store import (
    ConversationStore,
    ConversationArchived,
    ConversationNotFound,
)

from app.workspace.conversation_chat import (
    build_context,
    chat_in_conversation,
    ConversationInferenceError,
    MAX_CONTEXT_CHARS,
    MAX_HISTORY_TURNS,
)


class FakeEngine:

    def __init__(self):

        self.calls = []

    def stream_chat(self, messages):

        self.calls.append(messages)

        yield {
            "type": "delta",
            "text": "Test ",
        }

        yield {
            "type": "delta",
            "text": "response.",
        }

        yield {
            "type": "done",
        }


class IncompleteEngine:

    def stream_chat(self, messages):

        yield {
            "type": "delta",
            "text": "Incomplete answer",
        }


class EmptyEngine:

    def stream_chat(self, messages):

        yield {
            "type": "done",
        }


class FailedEngine:

    def stream_chat(self, messages):

        raise RuntimeError(
            "Simulated model failure"
        )

        yield


class ConversationChatTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.db_path = (
            Path(self.temp.name)
            / "conversation_test.db"
        )

        self.store = ConversationStore(
            self.db_path
        )

        self.chat = self.store.create(
            "Test chat"
        )

        self.chat_id = self.chat["id"]

        self.engine = FakeEngine()


    def tearDown(self):

        self.temp.cleanup()


    def ask(self, message):

        return chat_in_conversation(
            self.store,
            self.chat_id,
            message,
            engine_factory=lambda: self.engine,
        )


    def test_new_conversation_context(self):

        self.ask("Hello")

        messages = self.engine.calls[0]

        self.assertEqual(
            [m["role"] for m in messages],
            ["system", "user"],
        )

        self.assertEqual(
            messages[-1]["content"],
            "Hello",
        )


    def test_completed_turn_saved(self):

        result = self.ask("Hello")

        self.assertEqual(
            result["reply"],
            "Test response.",
        )

        saved = self.store.get(
            self.chat_id
        )["turns"]

        self.assertEqual(len(saved), 1)

        self.assertEqual(
            saved[0]["user_text"],
            "Hello",
        )

        self.assertEqual(
            saved[0]["assistant_text"],
            "Test response.",
        )


    def test_previous_turn_in_context(self):

        self.ask("My project is Orion.")

        self.ask("What is my project?")

        messages = self.engine.calls[-1]

        self.assertEqual(
            [m["role"] for m in messages],
            [
                "system",
                "user",
                "assistant",
                "user",
            ],
        )

        self.assertEqual(
            messages[1]["content"],
            "My project is Orion.",
        )


    def test_conversation_context_isolation(self):

        second = self.store.create(
            "Another chat"
        )

        self.store.append_turn(
            second["id"],
            "PRIVATE_SECOND_CHAT_CEDAR",
            "Understood.",
        )

        self.ask("PRIVATE_FIRST_CHAT_ORION")

        self.ask("What did I say previously?")

        context = str(
            self.engine.calls[-1]
        )

        self.assertIn(
            "PRIVATE_FIRST_CHAT_ORION",
            context,
        )

        self.assertNotIn(
            "PRIVATE_SECOND_CHAT_CEDAR",
            context,
        )

        second_turns = self.store.get(
            second["id"]
        )["turns"]

        self.assertEqual(
            len(second_turns), 1
        )


    def test_context_budget(self):

        turns = [
            {
                "user_text": "A" * 2000,
                "assistant_text": "B" * 5000,
            }
            for _ in range(10)
        ]

        messages = build_context(
            turns,
            "New message",
        )

        non_system_chars = sum(
            len(message["content"])
            for message in messages
            if message["role"] != "system"
        )

        self.assertLessEqual(
            non_system_chars,
            MAX_CONTEXT_CHARS,
        )

        self.assertLessEqual(
            len(messages),
            MAX_HISTORY_TURNS * 2 + 2,
        )


    def test_context_after_reopen(self):

        self.ask("Remember the label Orion.")

        reopened = ConversationStore(
            self.db_path
        )

        chat_in_conversation(
            reopened,
            self.chat_id,
            "What is the label?",
            engine_factory=lambda: self.engine,
        )

        context = str(
            self.engine.calls[-1]
        )

        self.assertIn(
            "Remember the label Orion.",
            context,
        )


    def test_archived_chat_rejected(self):

        self.store.set_archived(
            self.chat_id,
            True,
        )

        with self.assertRaises(
            ConversationArchived
        ):

            self.ask("Hello")

        self.assertEqual(
            self.engine.calls,
            [],
        )


    def test_unknown_chat_rejected(self):

        with self.assertRaises(
            ConversationNotFound
        ):

            chat_in_conversation(
                self.store,
                "unknown-id",
                "Hello",
                engine_factory=lambda: self.engine,
            )

        self.assertEqual(
            self.engine.calls,
            [],
        )


    def test_invalid_messages_rejected(self):

        for message in [
            "",
            "   ",
            "/run demo.py",
            "x" * 2001,
        ]:

            with self.assertRaises(ValueError):

                self.ask(message)

        self.assertEqual(
            self.engine.calls,
            [],
        )


    def test_incomplete_reply_not_saved(self):

        with self.assertRaises(
            ConversationInferenceError
        ):

            chat_in_conversation(
                self.store,
                self.chat_id,
                "Hello",
                engine_factory=IncompleteEngine,
            )

        self.assertEqual(
            self.store.get(self.chat_id)["turns"],
            [],
        )


    def test_empty_reply_not_saved(self):

        with self.assertRaises(
            ConversationInferenceError
        ):

            chat_in_conversation(
                self.store,
                self.chat_id,
                "Hello",
                engine_factory=EmptyEngine,
            )

        self.assertEqual(
            self.store.get(self.chat_id)["turns"],
            [],
        )


    def test_model_failure_not_saved(self):

        with self.assertRaises(
            ConversationInferenceError
        ):

            chat_in_conversation(
                self.store,
                self.chat_id,
                "Hello",
                engine_factory=FailedEngine,
            )

        self.assertEqual(
            self.store.get(self.chat_id)["turns"],
            [],
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)