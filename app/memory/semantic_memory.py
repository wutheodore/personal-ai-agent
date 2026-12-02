from app.knowledge.embeddings import (
    EmbeddingEngine,
    cosine_similarity,
)


class SemanticMemory:

    def __init__(self, memory_store):

        self.store = memory_store
        self.embedder = EmbeddingEngine()

        self.max_memories = 80
        self.max_conversations = 60
        self.batch_size = 16

        self.cache = {}

    # ==========================================
    # LOAD SAVED MEMORIES AND CONVERSATIONS
    # ==========================================

    def load_candidates(self):

        candidates = []

        memories = self.store.conn.execute(
            """
            SELECT id, note, created_at
            FROM memories
            ORDER BY id DESC
            LIMIT ?
            """,
            (self.max_memories,),
        ).fetchall()

        for row in memories:

            candidates.append({
                "kind": "memory",
                "id": row["id"],
                "text": row["note"],
                "created_at": row["created_at"],
            })

        conversations = self.store.conn.execute(
            """
            SELECT id, user_text, assistant_text, created_at
            FROM conversations
            WHERE substr(ltrim(user_text), 1, 1) != '/'
            ORDER BY id DESC
            LIMIT ?
            """,
            (self.max_conversations,),
        ).fetchall()

        for row in conversations:

            candidates.append({
                "kind": "conversation",
                "id": row["id"],
                "text": row["user_text"][:500],
                "answer": row["assistant_text"][:400],
                "created_at": row["created_at"],
            })

        return [
            item for item in candidates
            if item["text"].strip()
        ]

    # ==========================================
    # EMBEDDING CACHE
    # ==========================================

    def update_cache(self, candidates):

        valid_keys = {
            (item["kind"], item["id"])
            for item in candidates
        }

        self.cache = {
            key: vector
            for key, vector in self.cache.items()
            if key in valid_keys
        }

        pending = [
            item for item in candidates
            if (
                item["kind"],
                item["id"],
            ) not in self.cache
        ]

        for start in range(
            0,
            len(pending),
            self.batch_size,
        ):

            batch = pending[
                start:start + self.batch_size
            ]

            vectors = self.embedder.embed(
                [item["text"] for item in batch]
            )

            for item, vector in zip(batch, vectors):

                key = (
                    item["kind"],
                    item["id"],
                )

                self.cache[key] = vector

    # ==========================================
    # SEMANTIC MEMORY SEARCH
    # ==========================================

    def search(self, query):

        query = query.strip()

        if not query:
            raise ValueError("Memory query cannot be empty.")

        candidates = self.load_candidates()

        if not candidates:
            return []

        self.update_cache(candidates)

        query_vector = self.embedder.embed_query(
            query[:1000]
        )

        results = []

        for item in candidates:

            key = (
                item["kind"],
                item["id"],
            )

            vector = self.cache[key]

            score = cosine_similarity(
                query_vector,
                vector,
            )

            results.append({
                **item,
                "score": score,
            })

        results.sort(
            key=lambda item: item["score"],
            reverse=True,
        )

        return results

    def clear_cache(self):

        self.cache.clear()