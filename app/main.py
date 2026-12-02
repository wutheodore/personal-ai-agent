from app.core.workflow_agent import WorkflowAgent
from app.config import MODEL_NAME


def show_history(history):

    if not history:

        print("No conversation history.")
        return

    for row in history:

        print("\n" + "-" * 50)

        print(
            f"Conversation ID: {row['id']}"
        )

        print(
            f"Timestamp (UTC): {row['created_at']}"
        )

        print(
            f"\nYOU: {row['user_text']}"
        )

        print(
            f"\nAI: {row['assistant_text']}"
        )


def print_menu():

    print("=" * 55)
    print("         PERSONAL LOCAL AI AGENT V0.11")
    print("=" * 55)

    print(f"Model: {MODEL_NAME}")
    print("Engine: Ollama")
    print("Mode: Local AI")
    print("Cloud API: Disabled")
    print("Memory: SQLite Persistent Memory")

    print("-" * 55)

    print("GENERAL COMMANDS")
    print("/exit          - Exit the agent")
    print("/help          - Show commands")
    print("/clear         - Clear conversation history")
    print("/history       - Show saved conversations")

    print("\nAI TOOLS")
    print("/tools         - Show available tools")
    print("/calc          - Calculate an expression")
    print("/time          - Show current date and time")
    print("/system        - Show computer information")

    print("\nFILE TOOLS")
    print("/ls            - List project files")
    print("/read          - Read a project file")
    print("/search        - Search project files")
    print("/fileinfo      - Show file information")

    print("\nMEMORY COMMANDS")
    print("/remember      - Save a memory")
    print("/memories      - Show saved memories")
    print("/forget        - Delete a memory by ID")
    print("/forgetall     - Delete all saved memories")
    print("/searchhistory - Search conversations")
    print("/stats         - Show database information")

    print("\nKNOWLEDGE COMMANDS")
    print("/knowledge     - Show knowledge base statistics")
    print("/index         - Index knowledge documents")
    print("/documents     - List indexed documents")
    print("/rag           - Ask using local documents")
    print("/kbsearch      - Search document contents")
    print("/sources       - Show latest RAG sources")

    print("\nINTELLIGENT RETRIEVAL")
    print("/auto          - Automatic retrieval on/off/status")
    print("/recall        - Semantic memory search")
    print("/chat          - Normal chat without automatic retrieval")

    print("\nCODING COMMANDS")
    print("/review        - Review Python source code")
    print("/check         - Check Python syntax")
    print("/edit          - Generate AI edit proposal")
    print("/replace       - Propose exact text replacement")
    print("/diff          - Show pending code changes")
    print("/apply         - Approve pending changes")
    print("/cancel        - Discard pending changes")
    print("/undo          - Restore previous file version")

    print("\nEXECUTION COMMANDS")
    print("/run           - Propose Python execution")
    print("/approve       - Approve pending execution")
    print("/runpending    - Show pending execution")
    print("/reject        - Cancel pending execution")
    print("/output        - Show latest execution output")
    print("/diagnose      - Analyze execution results")

    print("\nTASK PLANNING COMMANDS")
    print("/plan          - Create a supervised repair task")
    print("/next          - Advance to the next task step")
    print("/taskstatus    - Show current task status")
    print("/taskreport    - Show task completion report")
    print("/taskredo      - Reject and regenerate task edit")
    print("/taskreplace   - Propose exact task correction")
    print("/taskcancel    - Cancel current task")

    print("\nWEB RESEARCH COMMANDS")
    print("/websearch     - Search Wikipedia articles")
    print("/papers        - Search academic publications")
    print("/webread       - Read public HTTPS webpage")
    print("/webask        - Answer using Wikipedia sources")
    print("/webaskurl     - Answer using a specified webpage")
    print("/websources    - Show latest web research sources")

    print("\nAUTOMATION WORKFLOW COMMANDS")
    print("/workflow      - Create automation workflow")
    print("/wfnext        - Execute next workflow step")
    print("/wfauto        - Advance until approval or completion")
    print("/wfstatus      - Display workflow progress")
    print("/wfreport      - Display saved workflow report")
    print("/wflist        - List saved workflows")
    print("/wfcancel      - Cancel active workflow")








    print("-" * 55)


def main():

    agent = WorkflowAgent()

    try:

        print_menu()

        while True:

            try:

                user_input = input(
                    "\nYou: "
                ).strip()

                if not user_input:
                    continue

                parts = user_input.split(
                    maxsplit=1
                )

                command = parts[0].lower()

                argument = (
                    parts[1].strip()
                    if len(parts) > 1
                    else ""
                )

                # Exit
                if user_input.lower() in (
                    "/exit", "exit", "quit"
                ):

                    print("\nMemory saved.")
                    print("Goodbye!")
                    break

                # Help
                elif command == "/help":

                    print_menu()

                # Display history
                elif command == "/history":

                    show_history(
                        agent.get_history()
                    )

                # Clear conversation history
                elif command == "/clear":

                    confirm = input(
                        "Delete saved conversation "
                        "history? (yes/no): "
                    ).strip().lower()

                    if confirm == "yes":

                        agent.clear_history()

                        print(
                            "Conversation history cleared."
                        )

                        print(
                            "Long-term memories retained."
                        )

                    else:

                        print("Cancelled.")

                # Save long-term memory
                elif command == "/remember":

                    if not argument:

                        print(
                            "Usage: /remember "
                            "your information"
                        )

                    else:

                        print(
                            agent.remember(argument)
                        )

                # Display memories
                elif command == "/memories":

                    memories = agent.list_memories()

                    if not memories:

                        print(
                            "No saved memories."
                        )

                    else:

                        print("\nSaved memories:")

                        for row in memories:

                            print(
                                f"[{row['id']}] "
                                f"{row['note']}"
                            )

                # Delete an individual memory
                elif command == "/forget":

                    if not argument.isdigit():

                        print(
                            "Usage: /forget ID"
                        )

                    else:

                        print(
                            agent.forget(
                                int(argument)
                            )
                        )

                # Delete all long-term memories
                elif command == "/forgetall":

                    confirm = input(
                        "Delete all long-term "
                        "memories? (yes/no): "
                    ).strip().lower()

                    if confirm == "yes":

                        agent.clear_memories()

                        print(
                            "All long-term memories deleted."
                        )

                    else:

                        print("Cancelled.")

                # Search conversation history
                elif command == "/searchhistory":

                    if not argument:

                        print(
                            "Usage: /searchhistory keyword"
                        )

                    else:

                        show_history(
                            agent.search_history(
                                argument
                            )
                        )

                # Database statistics
                elif command == "/stats":

                    stats = agent.memory_stats()

                    print("\nMemory Statistics")
                    print("-" * 40)

                    print(
                        "Saved conversations:",
                        stats["conversations"],
                    )

                    print(
                        "Saved memories:",
                        stats["memories"],
                    )

                    print(
                        "Database size:",
                        stats["size_bytes"],
                        "bytes",
                    )

                    print(
                        "Database:",
                        stats["database"],
                    )

                # Existing AI Agent and tools
                else:

                    print("\nAI is thinking...")

                    response = agent.ask(
                        user_input
                    )

                    print(f"\nAI: {response}")

            except KeyboardInterrupt:

                print("\nAgent stopped.")
                break

            except Exception as error:

                print(f"\nError: {error}")

    finally:

        agent.close()


if __name__ == "__main__":

    main()