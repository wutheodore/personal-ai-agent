from app.core.planning_agent import PlanningAgent
from app.tools.web_research import WebResearch


class ResearchAgent(PlanningAgent):

    def __init__(self):

        super().__init__()

        self.research = WebResearch(
            self.agent.engine
        )

    # ==========================================
    # WEB RESEARCH COMMAND ROUTER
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

        research_commands = {
            "/websearch",
            "/papers",
            "/webread",
            "/webask",
            "/webaskurl",
            "/websources",
        }

        if command not in research_commands:

            return super().ask(user_input)

        # Preserve supervised task boundaries.

        if self.planner.is_active():

            return (
                "A supervised coding task is active. "
                "Finish or cancel the task "
                "before starting web research."
            )

        # Display latest web sources.

        if command == "/websources":

            return self.research.show_sources()

        if not argument:

            return (
                f"Usage: {command} "
                "followed by a query or HTTPS URL."
            )

        self.research.last_sources = []

        # Wikipedia search.

        if command == "/websearch":

            print(
                "[Research: Searching Wikipedia]"
            )

            results = (
                self.research.search_wikipedia(
                    argument
                )
            )

            return self.research.format_results(
                results
            )

        # Academic publication search.

        if command == "/papers":

            print(
                "[Research: Searching Crossref]"
            )

            results = self.research.search_papers(
                argument
            )

            return self.research.format_results(
                results
            )

        # Public webpage extraction.

        if command == "/webread":

            print(
                "[Research: Retrieving webpage]"
            )

            page = self.research.read_page(
                argument
            )

            return self.research.format_results(
                [page]
            )

        # Wikipedia research answer.

        if command == "/webask":

            query, separator, question = (
                argument.partition("|")
            )

            if separator and not question.strip():

                return (
                    "Usage: /webask search topic "
                    "| your question"
                )

            print(
                "[Research: Gathering online evidence]"
            )

            return self.research.ask_wikipedia(
                query.strip(),
                question.strip() if separator else None,
            )

        # Answer using a particular webpage.

        if command == "/webaskurl":

            url, separator, question = (
                argument.partition("|")
            )

            if (
                not separator
                or not url.strip()
                or not question.strip()
            ):

                return (
                    "Usage: /webaskurl HTTPS_URL "
                    "| your question"
                )

            print(
                "[Research: Reading specified source]"
            )

            return self.research.ask_page(
                url.strip(),
                question.strip(),
            )

        return "Unsupported research command."