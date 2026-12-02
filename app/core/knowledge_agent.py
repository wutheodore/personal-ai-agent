from contextlib import closing

from app.core.persistent_agent import PersistentAgent
from app.knowledge.rag import KnowledgeBase


class KnowledgeAgent(PersistentAgent):

    def __init__(self):

        self.kb = KnowledgeBase()

        super().__init__()

        self.last_sources = []
        self.max_query_chars = 1000

    # ==========================================
    # KNOWLEDGE BASE STATISTICS
    # ==========================================

    def knowledge_stats(self):

        stats = self.kb.stats()

        return (
            "Knowledge Base Statistics\n"
            + "-" * 40
            + "\n"
            + f"Documents: {stats['documents']}\n"
            + f"Chunks: {stats['chunks']}\n"
            + f"Embedding model: "
            + f"{stats['embedding_model']}\n"
            + f"Database: {stats['database']}"
        )

    # ==========================================
    # INDEX DOCUMENTS
    # ==========================================

    def index_knowledge(self):

        self.last_sources = []

        print("[Knowledge indexing started]")

        result = self.kb.index_documents()

        return result

    # ==========================================
    # LIST INDEXED DOCUMENTS
    # ==========================================

    def list_documents(self):

        with closing(self.kb.connect()) as conn:

            rows = conn.execute("""
                SELECT
                    source,
                    COUNT(*) AS chunk_count
                FROM chunks
                GROUP BY source
                ORDER BY source
            """).fetchall()

        if not rows:

            return (
                "No indexed documents found. "
                "Use /index first."
            )

        lines = ["Indexed documents:"]

        for number, row in enumerate(
            rows,
            start=1,
        ):

            lines.append(
                f"{number}. {row['source']} "
                f"({row['chunk_count']} chunks)"
            )

        lines.append(
            f"\nTotal documents: {len(rows)}"
        )

        return "\n".join(lines)

    # ==========================================
    # QUERY VALIDATION
    # ==========================================

    def validate_query(self, query):

        query = query.strip()

        if not query:

            raise ValueError(
                "Please enter a question or search query."
            )

        if len(query) > self.max_query_chars:

            raise ValueError(
                "Query is too long. "
                "Maximum length is 1000 characters."
            )

        return query

    # ==========================================
    # SOURCE FORMATTING
    # ==========================================

    @staticmethod
    def format_source(number, item):

        first_line = (
            item["content"].splitlines() or [""]
        )[0]

        location = ""

        if first_line.startswith(
            (
                "[PDF page ",
                "[PowerPoint slide ",
                "[Word document body]",
                "[Text document]",
            )
        ):

            location = f"\nLocation: {first_line}"

        return (
            f"[Source {number}]\n"
            f"File: {item['source']}\n"
            f"Chunk: {item['chunk_number']}\n"
            f"Similarity: {item['score']:.4f}"
            f"{location}"
        )

    # ==========================================
    # SEMANTIC KNOWLEDGE SEARCH
    # ==========================================

    def search_knowledge(self, query):

        query = self.validate_query(query)

        results = self.kb.search(query)

        if not results:

            return (
                "Knowledge base is empty. "
                "Use /index first."
            )

        lines = ["Semantic search results:"]

        for number, item in enumerate(
            results,
            start=1,
        ):

            lines.append(
                self.format_source(number, item)
            )

            preview = item["content"][:500]

            if len(item["content"]) > 500:
                preview += "\n[Preview truncated]"

            lines.append(
                f"\nPreview:\n{preview}"
            )

            lines.append("-" * 40)

        return "\n\n".join(lines)

    # ==========================================
    # RETRIEVAL-AUGMENTED GENERATION
    # ==========================================

    def ask_knowledge(self, question):

        self.last_sources = []

        question = self.validate_query(question)

        print("[RAG: Searching local documents]")

        results = self.kb.search(question)

        if not results:

            return (
                "Knowledge base is empty. "
                "Use /index first."
            )

        print(
            f"[RAG: Retrieved {len(results)} chunks]"
        )

        for item in results:

            print(
                f"[Source: {item['source']} | "
                f"Similarity: {item['score']:.4f}]"
            )

        print("[RAG: Generating grounded answer]")

        response = self.kb.ask(
            question,
            results=results,
        )

        self.last_sources = results

        # Save the RAG conversation to persistent memory
        self.memory.save_turn(
            f"/rag {question}",
            response,
        )

        return response

    # ==========================================
    # DISPLAY LATEST RAG SOURCES
    # ==========================================

    def show_sources(self):

        if not self.last_sources:

            return (
                "No RAG sources available in this session. "
                "Use /rag followed by a question."
            )

        lines = ["Latest RAG retrieved sources:"]

        for number, item in enumerate(
            self.last_sources,
            start=1,
        ):

            lines.append(
                self.format_source(number, item)
            )

        return "\n\n".join(lines)

    # ==========================================
    # CLEAR CONVERSATION HISTORY
    # ==========================================

    def clear_history(self):

        super().clear_history()

        self.last_sources = []

    # ==========================================
    # UNIFIED COMMAND ROUTING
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

        # Knowledge database statistics
        if command == "/knowledge":

            return self.knowledge_stats()

        # Index documents
        if command == "/index":

            return self.index_knowledge()

        # List indexed documents
        if command == "/documents":

            return self.list_documents()

        # Semantic search
        if command == "/kbsearch":

            if not argument:

                return (
                    "Usage: /kbsearch your query"
                )

            return self.search_knowledge(argument)

        # RAG answer generation
        if command == "/rag":

            if not argument:

                return (
                    "Usage: /rag your question"
                )

            return self.ask_knowledge(argument)

        # Show latest retrieved sources
        if command == "/sources":

            return self.show_sources()

        # Preserve all previous AI Agent functionality
        return super().ask(user_input)