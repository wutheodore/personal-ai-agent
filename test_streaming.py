import io
import json
import unittest

from contextlib import closing

from app.core.streaming import (
    StreamingEngine,
    StreamError,
    parse_stream,
)


class TestStreamParser(unittest.TestCase):

    def make_stream(self, records):

        data = "".join(
            json.dumps(record, ensure_ascii=False)
            + "\n"
            for record in records
        )

        return io.BytesIO(
            data.encode("utf-8")
        )

    def test_text_chunks(self):

        stream = self.make_stream([
            {
                "message": {"content": "Hello"},
                "done": False,
            },
            {
                "message": {"content": " world"},
                "done": False,
            },
            {
                "done": True,
                "eval_count": 2,
                "eval_duration": 1000000000,
            },
        ])

        events = list(parse_stream(stream))

        self.assertEqual(
            events[0]["text"], "Hello"
        )

        self.assertEqual(
            events[1]["text"], " world"
        )

        self.assertEqual(
            events[2]["type"], "done"
        )

        self.assertEqual(
            events[2]["tokens_per_second"], 2.0
        )

    def test_unicode(self):

        stream = self.make_stream([
            {
                "message": {
                    "content": "Halo Indonesia \u4f60\u597d"
                },
                "done": False,
            },
            {"done": True},
        ])

        events = list(parse_stream(stream))

        self.assertEqual(
            events[0]["text"],
            "Halo Indonesia \u4f60\u597d",
        )

    def test_invalid_json(self):

        with self.assertRaises(StreamError):

            list(parse_stream(
                io.BytesIO(b"invalid json\n")
            ))

    def test_incomplete_stream(self):

        stream = self.make_stream([
            {
                "message": {
                    "content": "Partial answer"
                },
                "done": False,
            },
        ])

        with self.assertRaises(StreamError):
            list(parse_stream(stream))

    def test_ollama_error(self):

        stream = self.make_stream([
            {"error": "Model unavailable"},
        ])

        with self.assertRaises(StreamError):
            list(parse_stream(stream))

    def test_tool_call_rejected(self):

        stream = self.make_stream([
            {
                "message": {
                    "tool_calls": [
                        {
                            "function": {
                                "name": "example"
                            }
                        }
                    ]
                },
                "done": False,
            },
        ])

        with self.assertRaises(StreamError):
            list(parse_stream(stream))


def live_test():

    engine = StreamingEngine()

    messages = [
        {
            "role": "system",
            "content": (
                "You are a helpful AI assistant."
            ),
        },
        {
            "role": "user",
            "content": (
                "Explain machine learning "
                "in approximately 150 words."
            ),
        },
    ]

    print("\n" + "=" * 50)
    print("LIVE OLLAMA STREAMING TEST")
    print("=" * 50 + "\n")

    chunk_count = 0
    completed = False

    with closing(
        engine.stream_chat(messages)
    ) as events:

        for event in events:

            if event["type"] == "delta":

                print(
                    event["text"],
                    end="",
                    flush=True,
                )

                chunk_count += 1

            elif event["type"] == "done":

                completed = True

                print("\n\n" + "=" * 50)
                print("STREAMING METRICS")
                print("=" * 50)

                print(
                    "Text chunks:",
                    chunk_count,
                )

                print(
                    "Generated tokens:",
                    event["eval_count"],
                )

                print(
                    "First chunk:",
                    event["first_chunk_seconds"],
                    "seconds",
                )

                print(
                    "Total elapsed:",
                    event["elapsed_seconds"],
                    "seconds",
                )

                print(
                    "Generation speed:",
                    event["tokens_per_second"],
                    "tokens/sec",
                )

                print(
                    "Completion reason:",
                    event["done_reason"],
                )

    if not completed or chunk_count < 2:
        raise RuntimeError(
            "Live streaming test was incomplete."
        )

    print("\nLIVE STREAMING TEST PASSED")


if __name__ == "__main__":

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(
        TestStreamParser
    )

    result = unittest.TextTestRunner(
        verbosity=2
    ).run(suite)

    if not result.wasSuccessful():
        raise SystemExit(1)

    live_test()