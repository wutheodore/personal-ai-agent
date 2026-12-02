from app.tools.calculator import calculate
from app.tools.datetime_tool import get_current_datetime
from app.tools.system_tool import get_system_info

from app.tools.file_tool import (
    list_files,
    read_file,
    search_files,
    file_info,
)


def string_parameter(description):
    return {
        "type": "string",
        "description": description,
    }


def tool_definition(
    name,
    description,
    properties=None,
    required=None,
):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
    }


class ToolRegistry:
    def __init__(self):
        self.tools = {
            "calculator": calculate,
            "datetime": get_current_datetime,
            "system_info": get_system_info,
            "list_files": list_files,
            "read_file": read_file,
            "search_files": search_files,
            "file_info": file_info,
        }

    def execute(self, tool_name, *args, **kwargs):
        tool = self.tools.get(tool_name)

        if tool is None:
            return f"Unknown tool: {tool_name}"

        try:
            return tool(*args, **kwargs)

        except Exception as error:
            return f"Tool execution error: {error}"

    def list_tools(self):
        return "\n".join(
            f"- {name}"
            for name in self.tools
        )

    def get_tool_definitions(self):
        return [
            tool_definition(
                "calculator",
                "Calculate arithmetic expressions.",
                {
                    "expression": string_parameter(
                        "Expression such as 25 * 48"
                    ),
                },
                ["expression"],
            ),

            tool_definition(
                "datetime",
                "Get the actual current local date "
                "and time from Windows.",
            ),

            tool_definition(
                "system_info",
                "Get actual CPU, GPU, operating system "
                "and GPU memory information.",
            ),

            tool_definition(
                "list_files",
                "List accessible files and folders "
                "inside the project.",
                {
                    "path": string_parameter(
                        "Relative folder path. "
                        "Use . for the project root."
                    ),
                },
            ),

            tool_definition(
                "read_file",
                "Read source code or text content "
                "from an accessible project file.",
                {
                    "path": string_parameter(
                        "Relative file path, "
                        "such as app/main.py"
                    ),
                },
                ["path"],
            ),

            tool_definition(
                "search_files",
                "Search project files by filename "
                "or extension.",
                {
                    "query": string_parameter(
                        "Filename or extension, "
                        "for example .py"
                    ),
                    "path": string_parameter(
                        "Relative folder to search. "
                        "Default is the project root."
                    ),
                },
                ["query"],
            ),

            tool_definition(
                "file_info",
                "Get file size, extension and "
                "modification date.",
                {
                    "path": string_parameter(
                        "Relative file path."
                    ),
                },
                ["path"],
            ),
        ]