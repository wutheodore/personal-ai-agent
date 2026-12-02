from app.core.smart_agent import SmartKnowledgeAgent
from app.tools.code_editor import SafeCodeEditor


class CodingAgent(SmartKnowledgeAgent):

    def __init__(self):

        super().__init__()

        self.editor = SafeCodeEditor(
            self.agent.engine
        )

    # ==========================================
    # CODING COMMAND ROUTER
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

        # Python syntax checking
        if command == "/check":

            if not argument:

                return "Usage: /check filename.py"

            return self.editor.check(argument)

        # AI code review
        if command == "/review":

            if not argument:

                return "Usage: /review filename.py"

            return self.editor.review(argument)

        # AI-generated edit proposal
        if command == "/edit":

            if "|" not in argument:

                return (
                    "Usage: /edit filename.py "
                    "| Describe your requested change"
                )

            path, instruction = argument.split(
                "|", 1
            )

            return self.editor.propose(
                path.strip(),
                instruction.strip(),
            )

        # Deterministic text replacement
        if command == "/replace":

            fields = argument.split("|")

            if len(fields) != 3:

                return (
                    "Usage: /replace filename.py "
                    "| original text | new text"
                )

            path, old_text, new_text = [
                field.strip()
                for field in fields
            ]

            return self.editor.replace_text(
                path,
                old_text,
                new_text,
            )

        # Show pending proposal
        if command == "/diff":

            return self.editor.show_diff()

        # Apply approved edit
        if command == "/apply":

            if not argument:

                return "Usage: /apply proposal_id"

            return self.editor.apply(argument)

        # Cancel pending edit
        if command == "/cancel":

            return self.editor.cancel()

        # Undo the latest applied edit
        if command == "/undo":

            if not argument:

                return "Usage: /undo proposal_id"

            return self.editor.undo(argument)

        # Preserve all previous functionality
        return super().ask(user_input)
    