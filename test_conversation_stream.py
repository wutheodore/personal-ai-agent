import tempfile
import threading
import unittest

from pathlib import Path
from fastapi import HTTPException

from app.workspace.conversation_store import (
    ConversationStore,
)

from app.api.conversation_stream import (
    stream_worker,
)


class FakeEngine:

    def __init__(self):

        self.messages = []

    def stream_chat(
        self,
        messages,
        stop_event=None,
    ):

        self.messages = messages

        yield {
            "type": "delta",
            "text": "Hello ",
        }

        yield {
            "type": "delta",
            "text": "world.",
        }

        yield {
            "type": "done",
            "eval_count": 3,
            "tokens_per_second": 50.0,
        }


class IncompleteEngine:

    def stream_chat(
        self,
        messages,
        stop_event=None,
    ):

        yield {
            "type": "delta",
            "text": "Incomplete",
        }


class ConversationStreamTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.store = ConversationStore(
            Path(self.temp.name) / "test.db"
        )

        self.chat = self.store.create(
            "Streaming test"
        )

        self.chat_id = self.chat["id"]

        self.engine = FakeEngine()

        self.stop_event = threading.Event()

        self.events = []


    def tearDown(self):

        self.temp.cleanup()


    def run_stream(
        self,
        message="Hello",
        publish=None,
        engine_factory=None,
    ):

        return stream_worker(
            self.store,
            self.chat_id,
            message,
            publish or self.events.append,
            self.stop_event,
            engine_factory=(
                engine_factory
                or (lambda: self.engine)
            ),
        )


    def test_completed_stream_saved(self):

        result = self.run_stream()

        self.assertEqual(
            result["type"],
            "result",
        )

        self.assertEqual(
            result["reply"],
            "Hello world.",
        )

        turns = self.store.get(
            self.chat_id
        )["turns"]

        self.assertEqual(
            len(turns), 1
        )

        self.assertEqual(
            turns[0]["assistant_text"],
            "Hello world.",
        )


    def test_event_order(self):

        result = self.run_stream()

        self.assertEqual(
            [e["type"] for e in self.events],
            ["start", "delta", "delta"],
        )

        self.assertEqual(
            result["type"],
            "result",
        )


    def test_cancelled_stream_not_saved(self):

        def publish(event):

            self.events.append(event)

            if event["type"] == "delta":

                self.stop_event.set()

        result = self.run_stream(
            publish=publish
        )

        self.assertEqual(
            result["type"],
            "cancelled",
        )

        self.assertEqual(
            self.store.get(self.chat_id)["turns"],
            [],
        )


    def test_incomplete_stream_not_saved(self):

        with self.assertRaises(RuntimeError):

            self.run_stream(
                engine_factory=IncompleteEngine
            )

        self.assertEqual(
            self.store.get(self.chat_id)["turns"],
            [],
        )


    def test_conversation_isolation(self):

        another = self.store.create(
            "Another conversation"
        )

        self.store.append_turn(
            another["id"],
            "PRIVATE_OTHER_CHAT_CEDAR",
            "Understood.",
        )

        self.store.append_turn(
            self.chat_id,
            "PRIVATE_CURRENT_CHAT_ORION",
            "Understood.",
        )

        self.run_stream(
            "What is my project?"
        )

        context = str(
            self.engine.messages
        )

        self.assertIn(
            "PRIVATE_CURRENT_CHAT_ORION",
            context,
        )

        self.assertNotIn(
            "PRIVATE_OTHER_CHAT_CEDAR",
            context,
        )


    def test_archived_conversation_rejected(self):

        self.store.set_archived(
            self.chat_id,
            True,
        )

        with self.assertRaises(
            HTTPException
        ) as error:

            self.run_stream()

        self.assertEqual(
            error.exception.status_code,
            409,
        )

        self.assertEqual(
            self.events,
            [],
        )


    def test_slash_command_rejected(self):

        with self.assertRaises(
            HTTPException
        ) as error:

            self.run_stream(
                message="/run demo.py"
            )

        self.assertEqual(
            error.exception.status_code,
            422,
        )

        self.assertEqual(
            self.events,
            [],
        )


    def test_streaming_metrics_returned(self):

        result = self.run_stream()

        self.assertEqual(
            result["metrics"]["eval_count"],
            3,
        )

        self.assertEqual(
            result["metrics"]["tokens_per_second"],
            50.0,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)