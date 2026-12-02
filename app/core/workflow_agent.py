import secrets

from app.core.research_agent import ResearchAgent
from app.core.planning_agent import RepairTask
from app.memory.workflow_store import WorkflowStore


class WorkflowAgent(ResearchAgent):

    TEMPLATES = {
        "inspect": [
            "Inspect workspace",
            "Check Python syntax",
            "Generate AI code review",
        ],
        "research": [
            "Search Wikipedia",
            "Search academic publications",
            "Generate research summary",
        ],
        "test": [
            "Validate test script",
            "Execute approved unit tests",
            "Diagnose test results",
        ],
    }

    def __init__(self):

        super().__init__()

        self.workflow_store = WorkflowStore()

        self.workflow = None

        self.file_snapshot = None
        self.file_location = None
        self.web_results = []

    # ==========================================
    # WORKFLOW STATE
    # ==========================================

    def is_workflow_active(self):

        return (
            self.workflow is not None
            and self.workflow["status"] == "ACTIVE"
        )

    def record(self, action, detail=""):

        self.workflow["events"].append({
            "timestamp": self.workflow_store.timestamp(),
            "action": action,
            "detail": str(detail)[:4500],
        })

        self.workflow_store.save(
            self.workflow
        )

    # ==========================================
    # CREATE A WORKFLOW
    # ==========================================

    def start_workflow(self, argument):

        if self.is_workflow_active():

            return (
                "A workflow is already active. "
                "Use /wfstatus or /wfcancel."
            )

        if self.planner.is_active():

            return (
                "A repair task is active. "
                "Finish or cancel it first."
            )

        if self.editor.pending or self.runner.pending:

            return (
                "An independent edit or execution "
                "is pending. Resolve it first."
            )

        fields = argument.split(maxsplit=1)

        if len(fields) != 2:

            return (
                "Usage:\n"
                "/workflow inspect filename.py\n"
                "/workflow research topic\n"
                "/workflow test test_file.py"
            )

        kind = fields[0].lower()
        subject = fields[1].strip()

        if kind not in self.TEMPLATES:

            return (
                "Unsupported workflow.\n"
                "Available: inspect, research, test"
            )

        if not subject:

            return "A workflow subject is required."

        question = ""

        self.file_snapshot = None
        self.file_location = None
        self.web_results = []

        if kind in ("inspect", "test"):

            target, original, source = (
                self.editor.load_source(subject)
            )

            self.file_snapshot = original
            self.file_location = str(target)

        else:

            topic, separator, custom_question = (
                subject.partition("|")
            )

            subject = self.research.validate_query(
                topic
            )

            if separator:

                question = (
                    self.research.validate_query(
                        custom_question
                    )
                )

            else:

                question = (
                    f"Summarize the main concepts "
                    f"and academic background of {subject}."
                )

            self.research.last_sources = []

        self.workflow = {
            "id": secrets.token_hex(6),
            "kind": kind,
            "subject": subject,
            "question": question,
            "created_at": self.workflow_store.timestamp(),
            "status": "ACTIVE",
            "steps": list(self.TEMPLATES[kind]),
            "step": 0,
            "pending_id": None,
            "syntax_ok": None,
            "test_outcome": None,
            "test_count": None,
            "events": [],
        }

        self.record(
            "Workflow created",
            f"{kind}: {subject}",
        )

        return self.workflow_status()

    # ==========================================
    # VERIFY FILE CONSISTENCY
    # ==========================================

    def verify_workflow_file(self):

        if self.workflow["kind"] == "research":
            return

        target, current, source = (
            self.editor.load_source(
                self.workflow["subject"]
            )
        )

        if (
            str(target) != self.file_location
            or current != self.file_snapshot
        ):

            raise RuntimeError(
                "The workflow source file changed. "
                "Create a new workflow."
            )

    # ==========================================
    # DISPLAY WORKFLOW STATUS
    # ==========================================

    def workflow_status(self):

        if self.workflow is None:

            return "No workflow in this session."

        wf = self.workflow

        lines = [
            "Workflow Status",
            "=" * 45,
            f"ID: {wf['id']}",
            f"Type: {wf['kind']}",
            f"Subject: {wf['subject']}",
            f"Status: {wf['status']}",
            f"Progress: {wf['step']}/{len(wf['steps'])}",
            "",
            "Workflow steps:",
        ]

        for index, step in enumerate(
            wf["steps"]
        ):

            if index < wf["step"]:
                marker = "DONE"

            elif (
                index == wf["step"]
                and wf["status"] == "ACTIVE"
            ):

                marker = (
                    "AWAITING APPROVAL"
                    if wf["pending_id"]
                    else "READY"
                )

            else:
                marker = "NOT COMPLETED"

            lines.append(
                f"{index + 1}. [{marker}] {step}"
            )

        if wf["pending_id"]:

            lines.append(
                f"\nApprove: /approve {wf['pending_id']}"
            )

        elif self.is_workflow_active():

            lines.append(
                "\nUse /wfnext or /wfauto."
            )

        return "\n".join(lines)

    # ==========================================
    # FINISH WORKFLOW
    # ==========================================

    def finish_workflow(self, status, reason):

        wf = self.workflow

        pending_id = wf["pending_id"]

        if (
            self.runner.pending
            and self.runner.pending["id"] == pending_id
        ):

            self.runner.reject()

        wf["pending_id"] = None
        wf["status"] = status

        self.record(
            "Workflow finished",
            reason,
        )

        self.file_snapshot = None
        self.file_location = None

        return self.workflow_status() + "\n\n" + reason

    def cancel_workflow(self):

        if not self.is_workflow_active():

            return "No active workflow to cancel."

        return self.finish_workflow(
            "CANCELLED",
            "Workflow cancelled by user.",
        )

    # ==========================================
    # COMPLETE A WORKFLOW STEP
    # ==========================================

    def complete_step(self, action, result):

        self.workflow["step"] += 1

        self.record(
            action,
            result,
        )

        return (
            result
            + "\n\n"
            + self.workflow_status()
        )

    # ==========================================
    # CODE INSPECTION WORKFLOW
    # ==========================================

    def inspect_step(self):

        wf = self.workflow
        step = wf["step"]
        subject = wf["subject"]

        if step == 0:

            result = self.agent.registry.execute(
                "list_files",
                "coding_workspace",
            )

            return self.complete_step(
                "Workspace inspected",
                result,
            )

        if step == 1:

            error = self.editor.validate_syntax(
                self.file_snapshot,
                subject,
            )

            wf["syntax_ok"] = error is None

            result = (
                error
                or "Python syntax validation passed."
            )

            return self.complete_step(
                "Syntax checked",
                result,
            )

        if step == 2:

            review = self.editor.review(subject)

            self.complete_step(
                "AI code review generated",
                review,
            )

            status = (
                "COMPLETED"
                if wf["syntax_ok"]
                else "ISSUES FOUND"
            )

            summary = self.finish_workflow(
                status,
                "Code inspection finished. "
                "No source files were modified. "
                "AI findings require human verification.",
            )

            return review + "\n\n" + summary

        return "No inspection step available."

    # ==========================================
    # INTERNET RESEARCH WORKFLOW
    # ==========================================

    def research_step(self):

        wf = self.workflow
        step = wf["step"]
        subject = wf["subject"]

        if step == 0:

            print("[Workflow: Searching Wikipedia]")

            results = (
                self.research.search_wikipedia(
                    subject
                )
            )

            self.web_results.extend(results[:1])

            output = self.research.format_results(
                results
            )

            return self.complete_step(
                "Wikipedia search completed",
                output,
            )

        if step == 1:

            print("[Workflow: Searching Crossref]")

            results = self.research.search_papers(
                subject
            )

            self.web_results.extend(results[:2])

            output = self.research.format_results(
                results
            )

            return self.complete_step(
                "Academic search completed",
                output,
            )

        if step == 2:

            if not self.web_results:

                return self.finish_workflow(
                    "FAILED",
                    "No online sources were retrieved.",
                )

            sources = []

            for item in self.web_results:

                source = dict(item)

                source["text"] = (
                    source["text"][:800]
                )

                sources.append(source)

            summary = self.research.generate_answer(
                wf["question"],
                sources,
            )

            self.complete_step(
                "Research summary generated",
                summary,
            )

            status = self.finish_workflow(
                "COMPLETED",
                "Research retrieval and synthesis finished. "
                "Verify generated claims against the sources.",
            )

            return summary + "\n\n" + status

        return "No research step available."

    # ==========================================
    # SUPERVISED TESTING WORKFLOW
    # ==========================================

    def test_step(self):

        wf = self.workflow
        step = wf["step"]

        if step == 0:

            error = self.editor.validate_syntax(
                self.file_snapshot,
                wf["subject"],
            )

            wf["syntax_ok"] = error is None

            if error:

                return self.finish_workflow(
                    "FAILED",
                    error,
                )

            return self.complete_step(
                "Test script validated",
                "Python syntax check passed. "
                "No code executed.",
            )

        if step == 1:

            if wf["pending_id"]:

                return self.runner.show_pending()

            if self.runner.pending:

                raise RuntimeError(
                    "Conflicting execution proposal."
                )

            proposal = self.runner.propose(
                "python",
                wf["subject"],
            )

            if self.runner.pending is None:

                raise RuntimeError(
                    "Execution proposal was not created."
                )

            wf["pending_id"] = (
                self.runner.pending["id"]
            )

            self.record(
                "Awaiting execution approval",
                proposal,
            )

            return proposal

        if step == 2:

            diagnosis = self.runner.diagnose()

            self.complete_step(
                "AI diagnosis generated",
                diagnosis,
            )

            status = {
                "PASS": "COMPLETED",
                "FAIL": "FAILED",
                "INCONCLUSIVE": "INCONCLUSIVE",
            }[wf["test_outcome"]]

            summary = self.finish_workflow(
                status,
                f"Actual test outcome: "
                f"{wf['test_outcome']}. "
                f"Tests executed: {wf['test_count']}. "
                "No automatic repair was attempted.",
            )

            return diagnosis + "\n\n" + summary

        return "No testing step available."

    # ==========================================
    # APPROVE A WORKFLOW EXECUTION
    # ==========================================

    def approve_workflow(self, execution_id):

        wf = self.workflow

        if (
            wf["kind"] != "test"
            or wf["step"] != 1
            or not wf["pending_id"]
        ):

            return (
                "The workflow is not waiting "
                "for execution approval."
            )

        if execution_id != wf["pending_id"]:

            return (
                "Incorrect execution ID. "
                "Use /runpending."
            )

        if (
            self.runner.pending is None
            or self.runner.pending["id"] != execution_id
        ):

            return self.finish_workflow(
                "FAILED",
                "Expected execution proposal is missing.",
            )

        self.verify_workflow_file()

        self.record(
            "Execution authorized by user",
            execution_id,
        )

        output = self.runner.approve(
            execution_id
        )

        result = self.runner.last_result

        if (
            result is None
            or result["id"] != execution_id
        ):

            return self.finish_workflow(
                "FAILED",
                "No matching execution result captured.",
            )

        wf["pending_id"] = None

        outcome, count = (
            RepairTask.evaluate_tests(result)
        )

        wf["test_outcome"] = outcome
        wf["test_count"] = count

        self.record(
            "Execution result captured",
            output,
        )

        self.verify_workflow_file()

        return self.complete_step(
            "Unit tests evaluated",
            f"{output}\n\n"
            f"Test outcome: {outcome}\n"
            f"Tests executed: {count}\n"
            "Use /wfnext or /wfauto for diagnosis.",
        )

    # ==========================================
    # ADVANCE ONE STEP
    # ==========================================

    def workflow_next(self):

        if not self.is_workflow_active():

            return "No active workflow. Use /workflow."

        self.verify_workflow_file()

        wf = self.workflow

        if wf["pending_id"]:

            return self.runner.show_pending()

        if wf["step"] >= len(wf["steps"]):

            raise RuntimeError(
                "Unexpected workflow state."
            )

        self.record(
            "Step started",
            wf["steps"][wf["step"]],
        )

        if wf["kind"] == "inspect":

            return self.inspect_step()

        if wf["kind"] == "research":

            return self.research_step()

        if wf["kind"] == "test":

            return self.test_step()

        raise RuntimeError(
            "Unknown workflow type."
        )

    # ==========================================
    # ADVANCE UNTIL APPROVAL OR COMPLETION
    # ==========================================

    def workflow_auto(self):

        if not self.is_workflow_active():

            return "No active workflow."

        outputs = []

        # Bounded loop. Never approves execution.

        for _ in range(
            len(self.workflow["steps"])
        ):

            if not self.is_workflow_active():
                break

            previous_step = self.workflow["step"]

            result = self.workflow_next()

            outputs.append(result)

            if not self.is_workflow_active():
                break

            if self.workflow["pending_id"]:
                break

            if self.workflow["step"] == previous_step:
                break

        return "\n\n".join(outputs)

    # ==========================================
    # PERSISTENT WORKFLOW REPORT
    # ==========================================

    def workflow_report(self, workflow_id=""):

        if workflow_id:

            wf = self.workflow_store.get(
                workflow_id
            )

        elif self.workflow is not None:

            wf = self.workflow

        else:

            wf = self.workflow_store.latest()

        if wf is None:

            return "No matching workflow report."

        lines = [
            "Workflow Report",
            "=" * 45,
            f"ID: {wf['id']}",
            f"Type: {wf['kind']}",
            f"Subject: {wf['subject']}",
            f"Status: {wf['status']}",
            f"Created: {wf['created_at']}",
            f"Steps completed: "
            f"{wf['step']}/{len(wf['steps'])}",
        ]

        if wf["question"]:

            lines.append(
                f"Research question: {wf['question']}"
            )

        if wf["test_outcome"] is not None:

            lines.append(
                f"Test outcome: {wf['test_outcome']}"
            )

            lines.append(
                f"Tests executed: {wf['test_count']}"
            )

        if (
            wf["status"] == "ACTIVE"
            and (
                self.workflow is None
                or self.workflow["id"] != wf["id"]
            )
        ):

            lines.append(
                "Historical active state. "
                "This workflow cannot be resumed."
            )

        lines.append("\nActivity log:")

        for number, event in enumerate(
            wf["events"],
            start=1,
        ):

            lines.append(
                f"\n{number}. {event['action']}"
                f"\nTime: {event['timestamp']}"
                f"\n{event['detail']}"
            )

        return "\n".join(lines)

    # ==========================================
    # LIST SAVED WORKFLOWS
    # ==========================================

    def workflow_history(self):

        rows = (
            self.workflow_store.list_workflows()
        )

        if not rows:

            return "No saved workflows."

        lines = ["Saved Workflows:"]

        for row in rows:

            lines.append(
                f"\nID: {row['id']}"
                f"\nType: {row['kind']}"
                f"\nStatus: {row['status']}"
                f"\nUpdated: {row['updated_at']}"
                f"\nReport: /wfreport {row['id']}"
            )

        return "\n".join(lines)

    # ==========================================
    # UNIFIED COMMAND ROUTER
    # ==========================================

    def ask(self, user_input):

        text = user_input.strip()

        if not text:

            return "Please enter a command."

        parts = text.split(maxsplit=1)

        command = parts[0].lower()

        argument = (
            parts[1].strip()
            if len(parts) > 1
            else ""
        )

        if command == "/workflow":

            return self.start_workflow(argument)

        if command == "/wfstatus":

            return self.workflow_status()

        if command == "/wfreport":

            return self.workflow_report(argument)

        if command == "/wflist":

            return self.workflow_history()

        if command == "/wfcancel":

            return self.cancel_workflow()

        try:

            if command == "/wfnext":

                return self.workflow_next()

            if command == "/wfauto":

                return self.workflow_auto()

            if self.is_workflow_active():

                if command == "/approve":

                    return self.approve_workflow(
                        argument
                    )

                if command == "/reject":

                    return (
                        "Use /wfcancel to cancel "
                        "the active workflow."
                    )

                if command in (
                    "/runpending",
                    "/output",
                    "/read",
                    "/websources",
                ):

                    return super().ask(user_input)

                return (
                    "An automation workflow is active.\n"
                    "Use /wfnext, /wfauto, "
                    "/wfstatus or /wfcancel.\n"
                    "Independent actions are paused."
                )

        except Exception as error:

            if self.is_workflow_active():

                return self.finish_workflow(
                    "FAILED",
                    f"Workflow stopped: {error}. "
                    "Inspect any recorded side effects "
                    "before starting another workflow.",
                )

            raise

        return super().ask(user_input)

    # ==========================================
    # APPLICATION SHUTDOWN
    # ==========================================

    def close(self):

        try:

            if self.is_workflow_active():

                self.finish_workflow(
                    "INTERRUPTED",
                    "Application closed before "
                    "workflow completion.",
                )

        finally:

            super().close()