import asyncio
import logging
import sqlite3

from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from app.core.workflow_agent import WorkflowAgent
from app.config import MODEL_NAME
from app.workspace.activity_history import ActivityHistory


logger = logging.getLogger(__name__)


# ==========================================
# ALLOWED API COMMANDS
# ==========================================

ALLOWED_COMMANDS = frozenset({

    # General tools
    "/tools",
    "/calc",
    "/ls",
    "/read",
    "/search",
    "/fileinfo",
    "/time",
    "/system",

    # Knowledge and semantic memory
    "/knowledge",
    "/index",
    "/documents",
    "/kbsearch",
    "/rag",
    "/sources",
    "/auto",
    "/recall",

    # Coding assistant
    "/check",
    "/review",
    "/edit",
    "/replace",
    "/diff",
    "/cancel",

    # Controlled execution
    "/run",
    "/runpending",
    "/reject",
    "/output",
    "/diagnose",

    # Task planning
    "/plan",
    "/next",
    "/taskstatus",
    "/taskreport",
    "/taskredo",
    "/taskreplace",
    "/taskcancel",

    # Web research
    "/websearch",
    "/papers",
    "/webread",
    "/webask",
    "/webaskurl",
    "/websources",

    # Automation workflows
    "/workflow",
    "/wfnext",
    "/wfauto",
    "/wfstatus",
    "/wfreport",
    "/wflist",
    "/wfcancel",
})


# ==========================================
# AGENT SERVICE
# ==========================================

class AgentService:

    def __init__(self):

        self.agent = None

        self.executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="local-ai-agent",
        )

        self.inflight = None

    # ======================================
    # INITIALIZE AGENT
    # ======================================

    def initialize(self):

        self.agent = WorkflowAgent()

    async def start(self):

        loop = asyncio.get_running_loop()

        await loop.run_in_executor(
            self.executor,
            self.initialize,
        )

    # ======================================
    # SHUTDOWN
    # ======================================

    def close_agent(self):

        if self.agent is not None:

            self.agent.close()

            self.agent = None

    async def close(self):

        loop = asyncio.get_running_loop()

        try:

            await loop.run_in_executor(
                self.executor,
                self.close_agent,
            )

        finally:

            self.executor.shutdown(
                wait=True,
                cancel_futures=True,
            )

    # ======================================
    # SAFE RESPONSE SERIALIZATION
    # ======================================

    @staticmethod
    def serialize(value):

        return jsonable_encoder(
            value,
            custom_encoder={
                sqlite3.Row: lambda row: dict(row),
            },
        )

    # ======================================
    # SERIALIZED REQUEST EXECUTION
    # ======================================

    async def submit(self, operation, *args):

        if self.agent is None:

            raise HTTPException(
                status_code=503,
                detail="AI Agent is not initialized.",
            )

        if (
            self.inflight is not None
            and not self.inflight.done()
        ):

            raise HTTPException(
                status_code=409,
                detail=(
                    "The AI Agent is busy. "
                    "Finish the current request first."
                ),
            )

        loop = asyncio.get_running_loop()

        future = loop.run_in_executor(
            self.executor,
            operation,
            *args,
        )

        self.inflight = future

        try:

            return await asyncio.shield(future)

        except HTTPException:

            raise

        except PermissionError as error:

            raise HTTPException(
                status_code=403,
                detail=str(error),
            ) from error

        except FileNotFoundError as error:

            raise HTTPException(
                status_code=404,
                detail=str(error),
            ) from error

        except (ValueError, RuntimeError) as error:

            raise HTTPException(
                status_code=400,
                detail=str(error),
            ) from error

        except Exception as error:

            logger.exception(
                "Agent operation failed."
            )

            raise HTTPException(
                status_code=500,
                detail=(
                    "Internal agent error. "
                    "Check the backend terminal."
                ),
            ) from error

    # ======================================
    # STRUCTURED AGENT STATE
    # ======================================

    def state(self):

        execution = self.agent.runner.pending

        edit = self.agent.editor.pending

        task = self.agent.planner.task

        workflow = self.agent.workflow

        pending_execution = None
        pending_explorer_run = None
        pending_edit = None
        task_state = None
        workflow_state = None

        if execution is not None and execution.get("workspace_signature") is None:

            pending_execution = {
                "id": execution["id"],
                "action": execution["action"],
                "path": str(execution["path"]),
                "sha256": execution["sha256"],
            }

        if execution is not None and execution.get("workspace_signature") is not None:
            pending_explorer_run = {
                "id": execution["id"],
                "path": str(execution["path"]),
                "sha256": execution["sha256"],
            }

        if edit is not None:

            pending_edit = {
                "id": edit["id"],
                "path": str(edit["path"]),
            }

        if task is not None:

            task_state = {
                "id": task["id"],
                "status": task["status"],
                "stage": task["stage"],
                "target": task["target"],
                "test": task["test"],
            }

        if workflow is not None:

            workflow_state = {
                "id": workflow["id"],
                "kind": workflow["kind"],
                "status": workflow["status"],
                "subject": workflow["subject"],
                "step": workflow["step"],
                "total_steps": len(workflow["steps"]),
            }

        return {
            "version": "0.12",
            "model": MODEL_NAME,
            "engine": "Ollama",
            "mode": "local",
            "pending_execution": pending_execution,
            "pending_explorer_run": pending_explorer_run,
            "pending_edit": pending_edit,
            "task": task_state,
            "workflow": workflow_state,
        }

    # ======================================
    # FORMAT AGENT RESPONSE
    # ======================================

    def response(self, reply):

        return {
            "reply": str(reply),
            "state": self.state(),
        }

    # ======================================
    # NORMAL AI CHAT
    # ======================================

    def chat(self, message):

        message = message.strip()

        if not message:

            raise HTTPException(
                status_code=400,
                detail="Message cannot be empty.",
            )

        if message.startswith("/"):

            raise HTTPException(
                status_code=400,
                detail=(
                    "Slash commands must use "
                    "the command endpoint."
                ),
            )

        reply = self.agent.ask(message)

        return self.response(reply)

    # ======================================
    # EXECUTE ALLOWED AGENT COMMAND
    # ======================================

    def command(self, text):

        text = text.strip()

        if not text:

            raise HTTPException(
                status_code=400,
                detail="Command cannot be empty.",
            )

        command = text.split(
            maxsplit=1
        )[0].lower()

        if command not in ALLOWED_COMMANDS:

            raise HTTPException(
                status_code=400,
                detail=(
                    "Command is not allowed through "
                    "this endpoint."
                ),
            )

        operation = {
            "/plan": "task_plan", "/next": "task_advance",
            "/taskredo": "task_redo", "/taskreplace": "task_replace",
            "/taskcancel": "task_cancel", "/workflow": "workflow_create",
            "/wfnext": "workflow_advance", "/wfauto": "workflow_auto",
            "/wfcancel": "workflow_cancel",
        }.get(command)
        before = self.state() if operation else None
        try:
            reply = self.agent.ask(text)
            result = self.response(reply)
        except TimeoutError:
            if operation:
                try: ActivityHistory().record(operation, "timeout")
                except Exception: logger.warning("Activity history write failed.")
            raise
        except Exception:
            if operation:
                try:
                    ActivityHistory().record(operation, "failed")
                except Exception:
                    logger.warning("Activity history write failed.")
            raise
        if operation:
            try:
                after = result["state"]
                state = after.get("task") if operation.startswith("task_") else after.get("workflow")
                previous = before.get("task") if operation.startswith("task_") else before.get("workflow")
                status = str((state or {}).get("status", "")).upper()
                if operation.endswith("_cancel") and previous and (not state or status in {"CANCELLED", "CANCELED"}):
                    outcome = "cancelled"
                elif status in {"COMPLETED", "COMPLETE", "DONE"}:
                    outcome = "completed"
                elif status in {"FAILED", "ERROR", "ISSUES FOUND", "INCONCLUSIVE", "INTERRUPTED"}:
                    outcome = "failed"
                elif status in {"WAITING_APPROVAL", "AWAITING_APPROVAL", "PENDING_APPROVAL"} or after.get("pending_execution") or after.get("pending_edit"):
                    outcome = "waiting_approval"
                elif operation in {"task_plan", "workflow_create"} and state and (not previous or state.get("id") != previous.get("id")):
                    outcome = "proposed"
                elif status == "ACTIVE":
                    outcome = "active"
                else:
                    outcome = None
                if outcome is not None:
                    ActivityHistory().record(operation, outcome)
            except Exception:
                # Activity storage is best-effort and must not change operation success.
                logger.warning("Activity history write failed.")
        return result

    # ======================================
    # EXPLICIT APPROVAL
    # ======================================

    def approve(self, kind, approval_id):

        if kind == "execution":

            pending = self.agent.runner.pending
            command = "/approve"

        elif kind == "edit":

            pending = self.agent.editor.pending
            command = "/apply"

        else:

            raise HTTPException(
                status_code=400,
                detail="Invalid approval type.",
            )

        if pending is None:

            raise HTTPException(
                status_code=409,
                detail="No matching pending proposal.",
            )

        if pending["id"] != approval_id:

            raise HTTPException(
                status_code=409,
                detail="Incorrect approval ID.",
            )

        # Route through the existing agent so
        # task and workflow boundaries are preserved.

        operation = "execution_approval" if kind == "execution" else "edit_approval"
        try:
            reply = self.agent.ask(f"{command} {approval_id}")
            result = self.response(reply)
        except TimeoutError:
            try: ActivityHistory().record(operation, "timeout")
            except Exception: logger.warning("Activity history write failed.")
            raise
        except Exception:
            try: ActivityHistory().record(operation, "failed")
            except Exception: logger.warning("Activity history write failed.")
            raise
        try:
            state = result["state"]
            pending = state.get("pending_execution") if kind == "execution" else state.get("pending_edit")
            task = state.get("task")
            workflow = state.get("workflow")
            status = str((task or workflow or {}).get("status", "")).upper()
            outcome = "proposed" if pending else ("failed" if status in {"FAILED", "ERROR"} else "approved")
            ActivityHistory().record(operation, outcome)
            if kind == "execution" and not pending:
                execution = getattr(self.agent.runner, "last_result", None)
                if isinstance(execution, dict) and execution.get("id") == approval_id:
                    if execution.get("timed_out") is True:
                        run_outcome = "timeout"
                    elif execution.get("exit_code") == 0 and not execution.get("output_limited") and not execution.get("capture_incomplete"):
                        run_outcome = "completed"
                    else:
                        run_outcome = "failed"
                    category = "workflow" if workflow else "task" if task else "workspace"
                    ActivityHistory().record("workspace_run", run_outcome, category=category)
        except Exception:
            logger.warning("Activity history write failed.")
        return result

    # ======================================
    # CONVERSATION HISTORY
    # ======================================

    def history(self, limit):

        records = self.agent.get_history(limit)

        return {
            "items": self.serialize(records),
        }

    # ======================================
    # PERSISTENT MEMORY
    # ======================================

    def memories(self):

        records = self.agent.list_memories()

        return {
            "items": self.serialize(records),
        }

    def remember(self, note):

        result = self.agent.remember(note)

        return {
            "result": self.serialize(result),
            "items": self.serialize(
                self.agent.list_memories()
            ),
        }
