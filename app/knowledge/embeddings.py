import json
import os
import math
import urllib.request
import urllib.error


EMBEDDING_URL = os.environ.get("AGENT_OLLAMA_EMBEDDING_URL", "http://localhost:11434/api/embed")
EMBEDDING_MODEL = "nomic-embed-text:v1.5"


class EmbeddingEngine:

    def __init__(self):
        self.model = EMBEDDING_MODEL

    def embed(self, texts, query=False):

        if isinstance(texts, str):
            texts = [texts]

        if not texts:
            return []

        prefix = (
            "search_query: "
            if query
            else "search_document: "
        )

        payload = {
            "model": self.model,
            "input": [
                prefix + text for text in texts
            ],
            "truncate": False,
            "keep_alive": "1m",
        }

        request = urllib.request.Request(
            EMBEDDING_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json"
            },
            method="POST",
        )

        try:

            with urllib.request.urlopen(
                request,
                timeout=180,
            ) as response:

                result = json.loads(
                    response.read().decode("utf-8")
                )

            vectors = result["embeddings"]

            if len(vectors) != len(texts):
                raise RuntimeError(
                    "Incorrect embedding count."
                )

            normalized = []

            for vector in vectors:

                norm = math.sqrt(
                    sum(x * x for x in vector)
                )

                if not math.isfinite(norm) or norm == 0:
                    raise ValueError(
                        "Invalid embedding vector."
                    )

                normalized.append(
                    [x / norm for x in vector]
                )

            return normalized

        except urllib.error.HTTPError as error:

            details = error.read().decode(
                "utf-8",
                errors="replace",
            )

            raise RuntimeError(
                f"Embedding HTTP error: {details}"
            ) from error

        except urllib.error.URLError as error:

            raise RuntimeError(
                f"Cannot connect to Ollama: {error}"
            ) from error

    def embed_document(self, text):

        return self.embed(
            text,
            query=False,
        )[0]

    def embed_query(self, text):

        return self.embed(
            text,
            query=True,
        )[0]


def cosine_similarity(vector_a, vector_b):

    if len(vector_a) != len(vector_b):
        raise ValueError(
            "Embedding dimensions do not match."
        )

    norm_a = math.sqrt(
        sum(x * x for x in vector_a)
    )

    norm_b = math.sqrt(
        sum(x * x for x in vector_b)
    )

    if norm_a == 0 or norm_b == 0:
        return 0.0

    dot_product = sum(
        a * b
        for a, b in zip(vector_a, vector_b)
    )

    return dot_product / (norm_a * norm_b)