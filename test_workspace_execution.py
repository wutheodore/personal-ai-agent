import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from fastapi import HTTPException

from app.tools.command_runner import CommandRunner
from app.workspace import file_explorer
from app.api import file_explorer_routes as routes
from app.api.server import app


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "coding_workspace"
        self.root.mkdir()
        self.file = self.root / "demo.py"
        self.file.write_text('print("safe fixture")\n', encoding="utf-8")
        self.outside = Path(temp.name) / "outside.py"
        self.outside.write_text('print("outside")\n', encoding="utf-8")
        self.root_patch = patch.object(file_explorer, "ROOT", self.root)
        self.path_patch = patch("app.tools.command_runner.safe_path", lambda _path: self.root)
        self.root_patch.start(); self.path_patch.start()
        self.addCleanup(self.root_patch.stop); self.addCleanup(self.path_patch.stop)
        self.runner = CommandRunner(object(), object())
        self.token = "z" * 64

    def preview(self, path="demo.py"):
        return file_explorer.preview_file(path)

    def propose(self, path="demo.py"):
        preview = self.preview(path)
        import hashlib
        digest = hashlib.sha256(preview["content"].encode("utf-8")).hexdigest()
        return self.runner.propose_workspace_python(path, digest, preview["file"]["modified_at"])

    def test_proposal_does_not_execute_and_cancel_is_one_shot(self):
        self.file.write_text('raise RuntimeError("must not run")\n', encoding="utf-8")
        original = self.file.read_bytes()
        proposal = self.propose()
        self.assertEqual(self.file.read_bytes(), original)
        self.assertIsNone(self.runner.last_result)
        bypass = self.runner.approve(proposal["id"])
        self.assertIn("approve this run in Explorer", bypass)
        self.assertIsNotNone(self.runner.pending)
        self.assertIsNone(self.runner.last_result)
        self.runner.reject()
        self.assertEqual(self.file.read_bytes(), original)
        self.assertIn("No pending execution", self.runner.approve(proposal["id"]))

    def test_only_workspace_python_files_are_allowed(self):
        with self.assertRaises(PermissionError): self.propose("../outside.py")
        (self.root / "notes.txt").write_text("hello", encoding="utf-8")
        preview = self.preview("notes.txt")
        import hashlib
        with self.assertRaises(PermissionError):
            self.runner.propose_workspace_python("notes.txt", hashlib.sha256(preview["content"].encode()).hexdigest(), preview["file"]["modified_at"])

    def test_stale_bytes_and_replaced_identity_are_rejected(self):
        proposal = self.propose()
        self.file.write_text('print("changed")\n', encoding="utf-8")
        self.assertIn("Source file changed", self.runner.approve(proposal["id"], confirmed=True))
        self.assertIsNone(self.runner.last_result)
        proposal = self.propose()
        replacement = self.root / "replacement.py"
        replacement.write_bytes(self.file.read_bytes())
        os.replace(replacement, self.file)
        self.assertIn("Source file changed", self.runner.approve(proposal["id"], confirmed=True))
        self.assertIsNone(self.runner.last_result)

    def test_approved_run_reports_stdout_stderr_and_exit_code(self):
        self.file.write_text('import sys\nprint("out")\nprint("err", file=sys.stderr)\n', encoding="utf-8")
        proposal = self.propose()
        self.assertIsNone(self.runner.last_result)
        self.runner.approve(proposal["id"], confirmed=True)
        result = self.runner.last_result
        self.assertEqual(result["exit_code"], 0)
        self.assertIn("out", result["stdout"])
        self.assertIn("err", result["stderr"])
        self.assertEqual(result["path"], "demo.py")

    def test_timeout_and_output_are_bounded(self):
        self.file.write_text('import time\ntime.sleep(2)\n', encoding="utf-8")
        proposal = self.propose()
        with patch("app.tools.command_runner.EXECUTION_TIMEOUT", 0.1):
            self.runner.approve(proposal["id"], confirmed=True)
        self.assertTrue(self.runner.last_result["timed_out"])
        self.file.write_text('print("x" * 20000)\n', encoding="utf-8")
        proposal = self.propose()
        self.runner.approve(proposal["id"], confirmed=True)
        result = self.runner.last_result
        self.assertTrue(result["output_limited"])
        self.assertLessEqual(len(result["stdout"].encode()) + len(result["stderr"].encode()), 12000)

    def test_authenticated_api_approval_stale_and_replay(self):
        class Service:
            def __init__(self, runner): self.agent = type("Agent", (), {"runner":runner})()
            async def submit(self, fn, *args):
                try: return fn(*args)
                except PermissionError as exc: raise HTTPException(403, str(exc)) from exc
            def state(self): return {"pending_execution": self.agent.runner.pending, "pending_edit": None, "task": None, "workflow": None}

        service = Service(self.runner)
        previous = getattr(app.state, "service", None)
        app.state.service = service
        def restore():
            if previous is None: delattr(app.state, "service")
            else: app.state.service = previous
        self.addCleanup(restore)
        headers = {"Authorization": "Bearer " + self.token}
        client = TestClient(app, base_url="http://127.0.0.1")
        self.addCleanup(client.close)
        preview = self.preview()
        import hashlib
        body = {"path":"demo.py", "expected_preview_sha256":hashlib.sha256(preview["content"].encode()).hexdigest(), "modified_at":preview["file"]["modified_at"]}
        with patch.object(app.state, "api_token", self.token, create=True):
            self.assertEqual(client.post("/api/explorer/run/propose", json=body).status_code, 401)
            self.assertEqual(client.post("/api/explorer/run/propose", json={**body,"path":"../outside.py"}, headers=headers).status_code, 403)
            response = client.post("/api/explorer/run/propose", json=body, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            proposal = response.json()
            self.assertIsNone(self.runner.last_result)
            bad = {"id":proposal["id"], "expected_sha256":"0"*64, "confirmed":True}
            self.assertEqual(client.post("/api/explorer/run/approve", json=bad, headers=headers).status_code, 409)
            replacement = self.root / "replacement.py"
            replacement.write_bytes(self.file.read_bytes())
            os.replace(replacement, self.file)
            good = {"id":proposal["id"], "expected_sha256":proposal["sha256"], "confirmed":True}
            self.assertEqual(client.post("/api/explorer/run/approve", json=good, headers=headers).status_code, 409)
            self.assertIsNone(self.runner.last_result)
            self.assertEqual(client.post("/api/explorer/run/approve", json=good, headers=headers).status_code, 409)
            fresh = self.preview()
            fresh_body = {"path":"demo.py", "expected_preview_sha256":hashlib.sha256(fresh["content"].encode()).hexdigest(), "modified_at":fresh["file"]["modified_at"]}
            ready = client.post("/api/explorer/run/propose", json=fresh_body, headers=headers)
            self.assertEqual(ready.status_code, 200, ready.text)
            approved = ready.json()
            approval = {"id":approved["id"], "expected_sha256":approved["sha256"], "confirmed":True}
            completed = client.post("/api/explorer/run/approve", json=approval, headers=headers)
            self.assertEqual(completed.status_code, 200, completed.text)
            self.assertEqual(completed.json()["status"], "success")
            self.assertIn("safe fixture", completed.json()["stdout"])
            self.assertEqual(completed.json()["exit_code"], 0)
            self.assertEqual(client.post("/api/explorer/run/approve", json=approval, headers=headers).status_code, 409)

    def test_api_cancel_pending_and_confirmation_required(self):
        class Service:
            def __init__(self, runner): self.agent = type("Agent", (), {"runner":runner})()
            async def submit(self, fn, *args):
                try: return fn(*args)
                except PermissionError as exc: raise HTTPException(403, str(exc)) from exc
            def state(self): return {"pending_execution": self.agent.runner.pending, "pending_edit": None, "task": None, "workflow": None}
        service = Service(self.runner); previous = getattr(app.state, "service", None); app.state.service = service
        self.addCleanup(lambda: setattr(app.state, "service", previous) if previous is not None else delattr(app.state, "service"))
        client = TestClient(app, base_url="http://127.0.0.1"); self.addCleanup(client.close)
        headers={"Authorization":"Bearer "+self.token}; preview=self.preview()
        import hashlib
        body={"path":"demo.py","expected_preview_sha256":hashlib.sha256(preview["content"].encode()).hexdigest(),"modified_at":preview["file"]["modified_at"]}
        with patch.object(app.state,"api_token",self.token,create=True):
            proposal=client.post("/api/explorer/run/propose",json=body,headers=headers).json()
            no={"id":proposal["id"],"expected_sha256":proposal["sha256"],"confirmed":False}
            self.assertEqual(client.post("/api/explorer/run/approve",json=no,headers=headers).status_code,422)
            cancelled=client.post("/api/explorer/run/cancel",json={"id":proposal["id"]},headers=headers)
            self.assertEqual(cancelled.status_code,200,cancelled.text)
            self.assertEqual(cancelled.json()["status"],"cancelled")
            self.assertIsNone(self.runner.last_result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
