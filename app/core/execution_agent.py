from app.core.coding_agent import CodingAgent
from app.tools.command_runner import CommandRunner


class ExecutionAgent(CodingAgent):

    def __init__(self):

        super().__init__()

        self.runner = CommandRunner(
            self.editor,
            self.agent.engine,
        )

    # ==========================================
    # EXECUTION COMMAND ROUTER
    # ==========================================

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

        # Create execution proposal

        if command == "/run":

            fields = argument.split(
                maxsplit=1
            )

            if len(fields) != 2:

                return (
                    "Usage:\n"
                    "/run python filename.py\n"
                    "/run check filename.py"
                )

            action, path = fields

            return self.runner.propose(
                action,
                path,
            )

        # Approve execution

        if command == "/approve":

            if not argument:

                return (
                    "Usage: /approve execution_id"
                )

            return self.runner.approve(
                argument
            )

        # Show pending execution

        if command == "/runpending":

            return self.runner.show_pending()

        # Reject execution

        if command == "/reject":

            return self.runner.reject()

        # Display latest terminal output

        if command == "/output":

            return self.runner.show_output()

        # Diagnose latest execution

        if command == "/diagnose":

            return self.runner.diagnose()

        # Preserve previous functionality

        return super().ask(user_input)