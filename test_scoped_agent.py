import tempfile
import unittest
from pathlib import Path
from app.workspace.conversation_store import ConversationStore, ConversationArchived
from app.workspace.conversation_chat import ConversationInferenceError
from app.workspace.scoped_agent import scoped_chat, restricted_agent, SAFE_TOOLS


class Notes:
    def list_memories(self):
        return [{'note': 'SHARED_NOTE_TEST'}]

    def recent_turns(self, *args):
        raise AssertionError('Legacy history accessed')

    def save_turn(self, *args):
        raise AssertionError('Legacy history modified')


class KB:
    def search(self, question, top_k=3):
        return [{'source': 'test.txt', 'chunk_number': 1, 'content': 'Voltage is 12 V.', 'score': 1.0}]


class Engine:
    def __init__(self):
        self.calls = []
        self.tool_round = 0

    def chat_message(self, messages, tools=None, think=False):
        self.calls.append((list(messages), tools))
        if messages[-1]['content'] == 'Native calculator test':
            return {'content': '', 'tool_calls': [{'function': {'name': 'calculator', 'arguments': {'expression': '25*48'}}}]}
        return {'content': 'Test answer'}

    def chat(self, messages):
        self.calls.append((list(messages), None))
        return '12 V [Source 1]'


class ScopedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ConversationStore(Path(self.temp.name) / 'test.db')
        self.a = self.store.create('A')['id']
        self.b = self.store.create('B')['id']
        self.engine = Engine()

    def factory(self):
        agent = restricted_agent()
        agent.engine = self.engine
        return agent

    def ask(self, text, chat=None, auto=True):
        return scoped_chat(self.store, chat or self.a, text, memory=Notes(), kb=KB(),
                           needs_knowledge=lambda q: 'document' in q, auto_enabled=auto,
                           agent_factory=self.factory)

    def test_context_isolation_and_global_notes(self):
        self.store.append_turn(self.a, 'ONLY_A_731', 'Understood')
        self.store.append_turn(self.b, 'ONLY_B_942', 'Understood')
        self.ask('What did I say?')
        context = str(self.engine.calls[0][0])
        self.assertIn('ONLY_A_731', context)
        self.assertNotIn('ONLY_B_942', context)
        self.assertIn('SHARED_NOTE_TEST', context)
        self.assertEqual(len(self.store.get(self.b)['turns']), 1)

    def test_save_turn(self):
        result = self.ask('Hello')
        self.assertEqual(self.store.get(self.a)['turns'][0]['assistant_text'], result['reply'])

    def test_direct_calculator(self):
        self.assertIn('1200', self.ask('/calc 25*48')['reply'])
        self.assertEqual(self.engine.calls, [])

    def test_native_calculator(self):
        result = self.ask('Native calculator test')
        self.assertIn('1200', result['reply'])
        self.assertEqual(len(self.engine.calls), 2)

    def test_tool_allowlist(self):
        agent = restricted_agent()
        self.assertEqual(set(agent.registry.tools), SAFE_TOOLS)
        self.assertEqual({d['function']['name'] for d in agent.registry.get_tool_definitions()}, SAFE_TOOLS)
        self.assertIn('Unknown tool', agent.registry.execute('read_file', 'app/config.py'))

    def test_rag(self):
        result = self.ask('/rag What voltage?')
        self.assertEqual(result['route'], 'rag')
        self.assertIn('test.txt', result['reply'])
        self.assertIn('Voltage is 12 V.', str(self.engine.calls[0][0]))
        self.assertIsNone(self.engine.calls[0][1])

    def test_automatic_rag_and_off(self):
        self.assertEqual(self.ask('What does my document say?')['route'], 'rag')
        self.assertEqual(self.ask('What does my document say?', auto=False)['route'], 'chat')

    def test_reject_mutating_commands(self):
        for command in ('/run demo.py', '/approve', '/edit demo.py', '/index', '/recall note', '/wfauto'):
            with self.assertRaises(ValueError):
                self.ask(command)
        self.assertEqual(self.store.get(self.a)['turns'], [])

    def test_archived(self):
        self.store.set_archived(self.a, True)
        with self.assertRaises(ConversationArchived):
            self.ask('Hello')
        self.assertEqual(self.engine.calls, [])

    def test_generation_failure_not_saved(self):
        def fail(*args, **kwargs):
            raise RuntimeError('test failure')
        self.engine.chat_message = fail
        with self.assertRaises(ConversationInferenceError):
            self.ask('Hello')
        self.assertEqual(self.store.get(self.a)['turns'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
