import json
import urllib.request
import urllib.error

URL = "http://localhost:11434/api/chat"
MODEL = "qwen3:1.7b"

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": (
                "Calculate mathematical expressions. "
                "Use this tool for arithmetic questions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": (
                            "Arithmetic expression, "
                            "for example 25 * 48"
                        )
                    }
                },
                "required": ["expression"]
            }
        }
    }
]


def test_tool_calling(thinking):
    payload = {
        "model": MODEL,
        "stream": False,
        "think": thinking,
        "messages": [
            {
                "role": "user",
                "content": (
                    "Use the calculator tool to "
                    "calculate 25 * 48."
                )
            }
        ],
        "tools": TOOLS,
        "options": {
            "temperature": 0,
            "num_ctx": 4096,
            "num_predict": 2048
        }
    }

    request = urllib.request.Request(
        URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json"
        },
        method="POST"
    )

    print("\n" + "=" * 50)
    print(f"TEST: Thinking = {thinking}")
    print("=" * 50)

    try:
        with urllib.request.urlopen(
            request,
            timeout=180
        ) as response:
            result = json.loads(
                response.read().decode("utf-8")
            )

        print(json.dumps(result, indent=4))

        message = result.get("message", {})
        tool_calls = message.get("tool_calls", [])

        if tool_calls:
            print("\nSUCCESS: Tool call detected")

            for call in tool_calls:
                function = call.get("function", {})

                print(
                    "Tool:",
                    function.get("name")
                )

                print(
                    "Arguments:",
                    function.get("arguments")
                )
        else:
            print("\nFAILED: No tool call detected")
            print("Content:", message.get("content"))
            print(
                "Done reason:",
                result.get("done_reason")
            )

    except urllib.error.HTTPError as error:
        print(
            error.read().decode(
                "utf-8", errors="replace"
            )
        )

    except Exception as error:
        print("Error:", error)


if __name__ == "__main__":
    test_tool_calling(False)
    test_tool_calling(True)