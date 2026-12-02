import os

# Ollama configuration

OLLAMA_URL = os.environ.get("AGENT_OLLAMA_URL", "http://localhost:11434/api/chat")

MODEL_NAME = "qwen3:1.7b"

TEMPERATURE = 0.3

CONTEXT_LENGTH = 4096

MAX_OUTPUT_TOKENS = 1024

REQUEST_TIMEOUT = 180

MAX_HISTORY_TURNS = 5

SYSTEM_PROMPT = """
You are a personal local AI assistant.

Your responsibilities include:
- Answering questions
- Helping with programming
- Explaining artificial intelligence
- Helping with machine learning
- Assisting with research and daily tasks

Be accurate, helpful, and clear.
If you do not know something, say so.
Do not claim to have performed actions that
you have not actually performed.
"""