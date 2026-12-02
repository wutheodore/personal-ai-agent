import tempfile
import unittest

from pathlib import Path

from app.workspace.conversation_store import (
    ConversationStore,
    ConversationNotFound,
    ConversationArchived,
)


class ConversationTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.db_path = (
            Path(self.temp.name)
            / "conversations_test.db"
        )

        self.store = ConversationStore(
            self.db_path
        )


    def tearDown(self):

        self.temp.cleanup()


    def test_create_conversation(self):

        chat = self.store.create(
            "Machine Learning"
        )

        self.assertEqual(
            chat["title"],
            "Machine Learning",
        )

        self.assertFalse(chat["archived"])

        self.assertEqual(chat["turn_count"], 0)


    def test_unique_ids(self):

        first = self.store.create("First")

        second = self.store.create("Second")

        self.assertNotEqual(
            first["id"],
            second["id"],
        )


    def test_list_conversations(self):

        self.store.create("First")
        self.store.create("Second")

        chats = self.store.list_conversations()

        self.assertEqual(len(chats), 2)


    def test_rename(self):

        chat = self.store.create("Old title")

        updated = self.store.rename(
            chat["id"],
            "New title",
        )

        self.assertEqual(
            updated["title"],
            "New title",
        )


    def test_archive_and_restore(self):

        chat = self.store.create("Archive test")

        self.store.set_archived(
            chat["id"],
            True,
        )

        self.assertEqual(
            self.store.list_conversations(),
            [],
        )

        archived = self.store.list_conversations(
            archived=True
        )

        self.assertEqual(len(archived), 1)

        self.store.set_archived(
            chat["id"],
            False,
        )

        self.assertEqual(
            len(self.store.list_conversations()),
            1,
        )


    def test_conversation_isolation(self):

        first = self.store.create("First chat")

        second = self.store.create("Second chat")

        self.store.append_turn(
            first["id"],
            "My project is Orion.",
            "Understood.",
        )

        self.store.append_turn(
            second["id"],
            "My project is Cedar.",
            "Understood.",
        )

        first_turns = self.store.get(
            first["id"]
        )["turns"]

        second_turns = self.store.get(
            second["id"]
        )["turns"]

        self.assertEqual(
            first_turns[0]["user_text"],
            "My project is Orion.",
        )

        self.assertEqual(
            second_turns[0]["user_text"],
            "My project is Cedar.",
        )

        self.assertNotIn(
            "Cedar",
            str(first_turns),
        )

        self.assertNotIn(
            "Orion",
            str(second_turns),
        )


    def test_persistent_history(self):

        chat = self.store.create(
            "Persistence test"
        )

        self.store.append_turn(
            chat["id"],
            "Hello",
            "Hello, how can I help?",
        )

        reopened = ConversationStore(
            self.db_path
        )

        result = reopened.get(
            chat["id"]
        )

        self.assertEqual(
            result["conversation"]["turn_count"],
            1,
        )

        self.assertEqual(
            result["turns"][0]["user_text"],
            "Hello",
        )


    def test_archived_chat_is_readable(self):

        chat = self.store.create("Saved chat")

        self.store.append_turn(
            chat["id"],
            "Hello",
            "Hello again",
        )

        self.store.set_archived(
            chat["id"],
            True,
        )

        result = self.store.get(
            chat["id"]
        )

        self.assertEqual(
            len(result["turns"]),
            1,
        )


    def test_archived_chat_rejects_new_turns(self):

        chat = self.store.create("Archived chat")

        self.store.set_archived(
            chat["id"],
            True,
        )

        with self.assertRaises(
            ConversationArchived
        ):

            self.store.append_turn(
                chat["id"],
                "Hello",
                "Response",
            )

        self.assertEqual(
            self.store.get(chat["id"])["turns"],
            [],
        )


    def test_invalid_titles(self):

        for title in ["", "   ", "x" * 81]:

            with self.assertRaises(ValueError):

                self.store.create(title)


    def test_unknown_conversation(self):

        with self.assertRaises(
            ConversationNotFound
        ):

            self.store.get("unknown-id")


    def test_history_pagination(self):

        chat = self.store.create(
            "Pagination test"
        )

        for index in range(5):

            self.store.append_turn(
                chat["id"],
                f"Question {index}",
                f"Answer {index}",
            )

        latest = self.store.get(
            chat["id"],
            limit=2,
        )["turns"]

        self.assertEqual(
            latest[0]["user_text"],
            "Question 3",
        )

        self.assertEqual(
            latest[1]["user_text"],
            "Question 4",
        )

        older = self.store.get(
            chat["id"],
            limit=2,
            before_id=latest[0]["id"],
        )["turns"]

        self.assertEqual(
            older[0]["user_text"],
            "Question 1",
        )

        self.assertEqual(
            older[1]["user_text"],
            "Question 2",
        )


    def test_sql_injection_is_stored_as_text(self):

        title = "Test'; DROP TABLE conversations; --"

        chat = self.store.create(title)

        self.assertEqual(
            chat["title"],
            title,
        )

        self.assertEqual(
            len(self.store.list_conversations()),
            1,
        )


    def test_invalid_turn(self):

        chat = self.store.create("Invalid turn")

        with self.assertRaises(ValueError):

            self.store.append_turn(
                chat["id"],
                "",
                "Response",
            )

        result = self.store.get(
            chat["id"]
        )

        self.assertEqual(result["turns"], [])


if __name__ == "__main__":

    unittest.main(verbosity=2)