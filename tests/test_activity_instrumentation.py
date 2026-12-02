import unittest
from unittest.mock import patch

from app.api.service import AgentService
from app.workspace import activity_history


class ActivityInstrumentationTests(unittest.TestCase):
    def service_for(self, before, after, reply="ok", failure=None):
        service = AgentService()
        self.addCleanup(service.executor.shutdown, wait=True, cancel_futures=True)
        service.agent = type("Agent", (), {})()
        if failure is None:
            service.agent.ask = lambda _text: reply
        else:
            def ask(_text):
                raise failure
            service.agent.ask = ask
        states = iter([before, after])
        service.state = lambda: next(states)
        return service

    def test_task_plan_records_only_a_coarse_proposed_event(self):
        before = {"task": None, "workflow": None}
        after = {"task": {"id": "task-id", "status": "ACTIVE"}, "workflow": None,
                 "pending_execution": None, "pending_edit": None}
        service = self.service_for(before, after)
        with patch.object(activity_history.ActivityHistory, "record") as record:
            result = service.command("/plan C:\\private\\customer_source.py with sensitive details")
        self.assertEqual(result["reply"], "ok")
        record.assert_called_once_with("task_plan", "proposed")

    def test_failure_is_recorded_without_changing_failure_or_logging_arguments(self):
        before = {"task": {"id": "task-id", "status": "ACTIVE"}, "workflow": None}
        service = self.service_for(before, None, failure=RuntimeError("private traceback text"))
        with patch.object(activity_history.ActivityHistory, "record") as record:
            with self.assertRaisesRegex(RuntimeError, "private traceback text"):
                service.command("/next private argument")
        record.assert_called_once_with("task_advance", "failed")

    def test_no_op_cancel_does_not_claim_a_cancellation(self):
        empty = {"task": None, "workflow": None, "pending_execution": None, "pending_edit": None}
        service = self.service_for(empty, empty, reply="No active task to cancel.")
        with patch.object(activity_history.ActivityHistory, "record") as record:
            service.command("/taskcancel")
        record.assert_not_called()

    def test_approved_run_timeout_is_distinct_from_approval(self):
        service = AgentService()
        self.addCleanup(service.executor.shutdown, wait=True, cancel_futures=True)
        runner = type("Runner", (), {"pending": {"id": "approval-id"}, "last_result": None})()
        editor = type("Editor", (), {"pending": None})()
        service.agent = type("Agent", (), {"runner": runner, "editor": editor})()
        state = {"pending_execution": None, "pending_edit": None,
                 "task": None, "workflow": {"id": "wf-id", "status": "ACTIVE"}}
        service.state = lambda: state

        def approve(_command):
            runner.pending = None
            runner.last_result = {"id": "approval-id", "timed_out": True, "exit_code": -1}
            return "Execution finished."

        service.agent.ask = approve
        with patch.object(activity_history.ActivityHistory, "record") as record:
            service.approve("execution", "approval-id")
        self.assertEqual(record.call_args_list[0].args, ("execution_approval", "approved"))
        self.assertEqual(record.call_args_list[1].args, ("workspace_run", "timeout"))
        self.assertEqual(record.call_args_list[1].kwargs["category"], "workflow")
