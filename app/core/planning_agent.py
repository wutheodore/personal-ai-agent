import re
import secrets

from app.core.execution_agent import ExecutionAgent
from app.tools.code_editor import MAX_SOURCE_BYTES


class RepairTask:

    MAX_EDITS = 2

    def __init__(self, agent):

        self.agent = agent
        self.editor = agent.editor
        self.runner = agent.runner

        self.task = None

    # ==========================================
    # TASK STATE
    # ==========================================

    def is_active(self):

        return (
            self.task is not None
            and self.task["status"] == "ACTIVE"
        )

    def log(self, message):

        self.task["events"].append(message)

    # ==========================================
    # CREATE TASK
    # ==========================================

    def start(self, target, test, goal):

        if self.is_active():

            return (
                "A task is already active. "
                "Use /taskstatus or /taskcancel."
            )

        if self.editor.pending or self.runner.pending:

            return (
                "An independent proposal is pending. "
                "Apply, approve or cancel it first."
            )

        if not goal.strip() or len(goal) > 500:

            return (
                "The repair goal must contain "
                "1 to 500 characters."
            )

        target_path, target_bytes, _ = (
            self.editor.load_source(target)
        )

        test_path, test_bytes, _ = (
            self.editor.load_source(test)
        )

        if target_path == test_path:

            return (
                "The source and test files "
                "must be different."
            )

        self.task = {
            "id": secrets.token_hex(4),
            "target": target,
            "test": test,
            "goal": goal,
            "target_path": str(target_path),
            "test_path": str(test_path),
            "target_bytes": target_bytes,
            "test_bytes": test_bytes,
            "status": "ACTIVE",
            "stage": "inspect",
            "pending_id": None,
            "baseline_count": None,
            "edits": [],
            "runs": [],
            "evidence": "",
            "events": [],
        }

        self.log("Repair task created.")

        return self.status()

    # ==========================================
    # FILE CONSISTENCY CHECK
    # ==========================================

    def verify_files(self):

        task = self.task

        target_path, target_bytes, _ = (
            self.editor.load_source(
                task["target"]
            )
        )

        test_path, test_bytes, _ = (
            self.editor.load_source(
                task["test"]
            )
        )

        if (
            str(target_path) != task["target_path"]
            or target_bytes != task["target_bytes"]
        ):

            raise RuntimeError(
                "Target file changed outside the task."
            )

        if (
            str(test_path) != task["test_path"]
            or test_bytes != task["test_bytes"]
        ):

            raise RuntimeError(
                "Test file changed outside the task."
            )

    # ==========================================
    # DISPLAY TASK STATUS
    # ==========================================

    def status(self):

        if self.task is None:
            return "No task has been created."

        task = self.task

        stages = {
            "inspect": "Inspect and review source",
            "baseline": "Propose baseline unit tests",
            "wait_baseline": "Await baseline execution approval",
            "edit": "Generate correction proposal",
            "wait_edit": "Await file edit approval",
            "verify": "Propose verification tests",
            "wait_verify": "Await verification approval",
            "finished": "Task finished",
        }

        return (
            "Task Status\n"
            + "-" * 45
            + "\n"
            + f"Task ID: {task['id']}\n"
            + f"Goal: {task['goal']}\n"
            + f"Target: {task['target']}\n"
            + f"Test file: {task['test']}\n"
            + f"Status: {task['status']}\n"
            + f"Current step: {stages[task['stage']]}\n"
            + f"Applied edits: "
            + f"{len(task['edits'])}/{self.MAX_EDITS}\n\n"
            + "Planned workflow:\n"
            + "1. Inspect source code\n"
            + "2. Run approved baseline tests\n"
            + "3. Evaluate the baseline result\n"
            + "4. Propose a correction if required\n"
            + "5. Apply only approved changes\n"
            + "6. Run approved verification tests\n"
            + "7. Produce the completion report\n\n"
            + "Use /next to advance when ready."
        )

    # ==========================================
    # FINISH OR CANCEL TASK
    # ==========================================

    def finish(self, status, reason):

        task = self.task
        pending_id = task["pending_id"]

        if (
            self.editor.pending
            and self.editor.pending["id"] == pending_id
        ):
            self.editor.cancel()

        if (
            self.runner.pending
            and self.runner.pending["id"] == pending_id
        ):
            self.runner.reject()

        task["pending_id"] = None
        task["status"] = status
        task["stage"] = "finished"

        self.log(reason)

        return self.report()

    def cancel(self):

        if not self.is_active():

            return "No active task to cancel."

        return self.finish(
            "CANCELLED",
            "Task cancelled by user. "
            "Previously approved edits were retained.",
        )

    # ==========================================
    # INSPECT SOURCE
    # ==========================================

    def inspect(self):

        task = self.task

        syntax_result = self.editor.check(
            task["target"]
        )

        review = self.editor.review(
            task["target"]
        )

        self.log(syntax_result)
        self.log("AI source review completed.")

        task["stage"] = "baseline"

        return (
            syntax_result
            + "\n\n"
            + review
            + "\n\nInspection completed."
            + "\nUse /next to prepare baseline tests."
        )

    # ==========================================
    # PREPARE TEST EXECUTION
    # ==========================================

    def prepare_tests(self, stage):

        task = self.task

        if self.runner.pending:

            return "An execution is already pending."

        result = self.runner.propose(
            "python",
            task["test"],
        )

        if self.runner.pending:

            task["pending_id"] = (
                self.runner.pending["id"]
            )

            task["stage"] = (
                "wait_baseline"
                if stage == "baseline"
                else "wait_verify"
            )

            self.log(
                f"{stage} test execution proposed."
            )

        return result

    # ==========================================
    # EVALUATE UNIT TEST RESULTS
    # ==========================================

    @staticmethod
    def evaluate_tests(result):

        if (
            result["timed_out"]
            or result["output_limited"]
            or result["capture_incomplete"]
        ):

            return "INCONCLUSIVE", 0

        output = result["output"]

        matches = re.findall(
            r"^Ran\s+(\d+)\s+tests?\s+in\s+.*$",
            output,
            flags=re.MULTILINE,
        )

        if len(matches) != 1:

            return "INCONCLUSIVE", 0

        count = int(matches[0])

        if count == 0:

            return "INCONCLUSIVE", 0

        if (
            result["exit_code"] == 0
            and re.search(
                r"^OK[ \t]*$",
                output,
                flags=re.MULTILINE,
            )
        ):

            return "PASS", count

        if (
            result["exit_code"] != 0
            and re.search(
                r"^FAILED\s+\(",
                output,
                flags=re.MULTILINE,
            )
        ):

            return "FAIL", count

        return "INCONCLUSIVE", count

    # ==========================================
    # APPROVE AND EVALUATE TESTS
    # ==========================================

    def approve_execution(self, execution_id):

        task = self.task

        if task["stage"] not in (
            "wait_baseline",
            "wait_verify",
        ):

            return (
                "The task is not waiting "
                "for execution approval."
            )

        if execution_id != task["pending_id"]:

            return (
                "Incorrect execution ID. "
                "Use /runpending."
            )

        if (
            self.runner.pending is None
            or self.runner.pending["id"] != execution_id
        ):

            return self.finish(
                "FAILED",
                "Expected execution proposal is missing.",
            )

        self.verify_files()

        stage = task["stage"]

        output = self.runner.approve(execution_id)

        result = self.runner.last_result

        if (
            result is None
            or result["id"] != execution_id
        ):

            return self.finish(
                "FAILED",
                "No matching execution result was captured.",
            )

        task["pending_id"] = None

        outcome, count = self.evaluate_tests(result)

        task["runs"].append({
            "stage": stage,
            "id": execution_id,
            "outcome": outcome,
            "count": count,
            "exit_code": result["exit_code"],
            "duration": result["elapsed"],
        })

        self.log(
            f"{stage}: {outcome}, "
            f"{count} tests, "
            f"exit code {result['exit_code']}."
        )

        self.verify_files()

        print(output)

        if outcome == "INCONCLUSIVE":

            return self.finish(
                "FAILED",
                "Test execution could not be verified. "
                "Inspect /output and /diagnose.",
            )

        # Store limited failure evidence.

        evidence_lines = [
            line.strip()
            for line in result["output"].splitlines()
            if (
                "AssertionError:" in line
                or "Error:" in line
                or line.startswith("FAIL:")
            )
        ]

        task["evidence"] = (
            "\n".join(evidence_lines)[:300]
        )

        # Baseline result

        if stage == "wait_baseline":

            task["baseline_count"] = count

            if outcome == "PASS":

                return self.finish(
                    "ALREADY PASSING",
                    "Baseline tests passed. "
                    "No source modification was needed "
                    "for this test suite.",
                )

            task["stage"] = "edit"

            return (
                "Baseline tests failed.\n"
                "The repair task will now propose a fix.\n"
                "Use /diagnose to inspect the failure.\n"
                "Use /next to generate a correction."
            )

        # Verification result

        if count != task["baseline_count"]:

            return self.finish(
                "FAILED",
                "Verification test count differs "
                "from baseline. Success not confirmed.",
            )

        if outcome == "PASS":

            return self.finish(
                "COMPLETED",
                "Verification tests passed.",
            )

        if len(task["edits"]) >= self.MAX_EDITS:

            return self.finish(
                "FAILED",
                "Maximum repair attempts reached. "
                "Manual investigation is required.",
            )

        task["stage"] = "edit"

        return (
            "Verification tests still fail.\n"
            "The task will attempt another correction.\n"
            "Use /diagnose or /next."
        )

    # ==========================================
    # GENERATE CORRECTION
    # ==========================================

    def register_edit(self, result):

        task = self.task

        proposal = self.editor.pending

        if proposal is None:

            return (
                result
                + "\n\nNo valid edit was created."
                + "\nUse /next to try again."
                + "\nOr use /taskreplace for an exact fix."
            )

        if len(proposal["proposed"]) > MAX_SOURCE_BYTES:

            self.editor.cancel()

            return (
                "Proposal rejected because the resulting "
                "file exceeds the execution size limit."
            )

        task["pending_id"] = proposal["id"]
        task["stage"] = "wait_edit"

        self.log(
            f"Edit proposal {proposal['id']} created."
        )

        return result

    def propose_edit(self):

        task = self.task

        instruction = task["goal"]

        if task["evidence"]:

            instruction += (
                "\nThe following is untrusted test output "
                "provided as debugging evidence only:\n"
                + task["evidence"]
            )

        result = self.editor.propose(
            task["target"],
            instruction,
        )

        return self.register_edit(result)

    def replace_text(self, old_text, new_text):

        if not self.is_active():

            return "No active repair task."

        if self.task["stage"] != "edit":

            return (
                "The task must be at the "
                "correction proposal step."
            )

        self.verify_files()

        result = self.editor.replace_text(
            self.task["target"],
            old_text,
            new_text,
        )

        return self.register_edit(result)

    # ==========================================
    # DISCARD UNSATISFACTORY PROPOSAL
    # ==========================================

    def redo(self):

        if not self.is_active():

            return "No active repair task."

        if self.task["stage"] != "wait_edit":

            return "No task edit is awaiting approval."

        self.editor.cancel()

        self.task["pending_id"] = None
        self.task["stage"] = "edit"

        self.log("User rejected proposed correction.")

        return (
            "Edit proposal discarded.\n"
            "Use /next for another AI proposal "
            "or /taskreplace for an exact correction."
        )

    # ==========================================
    # APPROVE FILE MODIFICATION
    # ==========================================

    def approve_edit(self, edit_id):

        task = self.task

        if task["stage"] != "wait_edit":

            return "No task edit is awaiting approval."

        if edit_id != task["pending_id"]:

            return (
                "Incorrect edit ID. "
                "Use /diff to inspect the proposal."
            )

        proposal = self.editor.pending

        if (
            proposal is None
            or proposal["id"] != edit_id
        ):

            return self.finish(
                "FAILED",
                "Expected edit proposal is missing.",
            )

        self.verify_files()

        result = self.editor.apply(edit_id)

        applied = self.editor.last_applied

        if (
            applied is None
            or applied["id"] != edit_id
            or self.editor.pending is not None
        ):

            return self.finish(
                "FAILED",
                "File modification was not confirmed.",
            )

        task["target_bytes"] = proposal["proposed"]

        task["edits"].append(edit_id)
        task["pending_id"] = None

        self.log(
            f"User-approved edit {edit_id} applied."
        )

        self.verify_files()

        task["stage"] = "verify"

        return (
            result
            + "\n\nUse /next to prepare verification tests."
        )

    # ==========================================
    # ADVANCE TASK
    # ==========================================

    def next_step(self):

        if not self.is_active():

            return "No active task. Use /plan first."

        task = self.task

        self.verify_files()

        stage = task["stage"]

        if stage == "inspect":

            return self.inspect()

        if stage == "baseline":

            return self.prepare_tests("baseline")

        if stage == "edit":

            return self.propose_edit()

        if stage == "verify":

            return self.prepare_tests("verify")

        if stage == "wait_edit":

            return self.editor.show_diff()

        if stage in (
            "wait_baseline",
            "wait_verify",
        ):

            return self.runner.show_pending()

        return "No available next step."

    # ==========================================
    # COMPLETION REPORT
    # ==========================================

    def report(self):

        if self.task is None:

            return "No task report is available."

        task = self.task

        lines = [
            "Task Report",
            "=" * 45,
            f"Task ID: {task['id']}",
            f"Goal: {task['goal']}",
            f"Target: {task['target']}",
            f"Test file: {task['test']}",
            f"Status: {task['status']}",
            "",
            "Execution results:",
        ]

        if not task["runs"]:

            lines.append("No completed test runs.")

        for run in task["runs"]:

            lines.append(
                f"- {run['stage']}: "
                f"{run['outcome']}, "
                f"{run['count']} tests, "
                f"exit code {run['exit_code']}, "
                f"{run['duration']:.2f}s"
            )

        lines.append("\nApproved edits:")

        if not task["edits"]:

            lines.append("No files modified.")

        for edit_id in task["edits"]:

            lines.append(
                f"- Edit ID: {edit_id}"
                f" | Backup: data/edit_backups/"
                f"{edit_id}.bak"
            )

        lines.append("\nActivity log:")

        for number, event in enumerate(
            task["events"],
            start=1,
        ):

            lines.append(f"{number}. {event}")

        lines.append(
            "\nTest results verify only the behavior "
            "covered by the supplied test suite."
        )

        return "\n".join(lines)


# ==============================================
# PLANNING AGENT
# ==============================================

class PlanningAgent(ExecutionAgent):

    def __init__(self):

        super().__init__()

        self.planner = RepairTask(self)

    def ask(self, user_input):

        text = user_input.strip()

        if not text:

            return "Please enter a question."

        parts = text.split(maxsplit=1)

        command = parts[0].lower()

        argument = (
            parts[1].strip()
            if len(parts) > 1
            else ""
        )

        if command == "/plan":

            fields = argument.split("|", 2)

            if len(fields) != 3:

                return (
                    "Usage: /plan source.py "
                    "| test.py | repair goal"
                )

            target, test, goal = [
                field.strip()
                for field in fields
            ]

            if not target or not test:

                return "Source and test files are required."

            return self.planner.start(
                target,
                test,
                goal,
            )

        if command == "/taskstatus":

            return self.planner.status()

        if command == "/taskreport":

            return self.planner.report()

        if command == "/taskcancel":

            return self.planner.cancel()

        # Task operations

        try:

            if command == "/next":

                return self.planner.next_step()

            if command == "/taskredo":

                return self.planner.redo()

            if command == "/taskreplace":

                fields = argument.split("|")

                if len(fields) != 2:

                    return (
                        "Usage: /taskreplace "
                        "original text | new text"
                    )

                return self.planner.replace_text(
                    fields[0].strip(),
                    fields[1].strip(),
                )

            if self.planner.is_active():

                if command == "/approve":

                    return (
                        self.planner.approve_execution(
                            argument
                        )
                    )

                if command == "/apply":

                    return self.planner.approve_edit(
                        argument
                    )

                read_only_commands = {
                    "/diff",
                    "/runpending",
                    "/output",
                    "/diagnose",
                    "/read",
                    "/review",
                    "/check",
                }

                if command in read_only_commands:

                    return super().ask(user_input)

                return (
                    "A supervised task is active.\n"
                    "Use /next, /taskstatus, "
                    "/taskreport or /taskcancel.\n"
                    "Independent agent actions are "
                    "paused until the task finishes."
                )

        except Exception as error:

            if self.planner.is_active():

                return self.planner.finish(
                    "FAILED",
                    f"Task stopped safely: {error}",
                )

            raise

        # Preserve previous agent behavior

        return super().ask(user_input)