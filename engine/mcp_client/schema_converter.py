"""MCP Tool JSON Schema 到 OpenAI/DeepSeek 与 Gemini Tool Calling 格式的无损转换器。"""
from __future__ import annotations

from typing import Any

from google.genai import types as genai_types

from engine.schemas import MCPToolSpec

TOOL_NAME_DOT = "."
TOOL_NAME_SAFE_SEP = "__"
_UNSUPPORTED_GEMINI_KEYS = frozenset({"$schema", "additionalProperties", "default"})


def normalize_tool_name(mcp_tool_name: str) -> str:
    """将带点号的 MCP 工具名（如 doc.search_game_docs）转为 LLM 函数名安全格式。"""
    return mcp_tool_name.replace(TOOL_NAME_DOT, TOOL_NAME_SAFE_SEP)


def denormalize_tool_name(llm_tool_name: str, known_names: set[str] | None = None) -> str:
    """将 LLM 返回的函数名还原为原始 MCP 工具名。"""
    if known_names and llm_tool_name in known_names:
        return llm_tool_name
    candidate = llm_tool_name.replace(TOOL_NAME_SAFE_SEP, TOOL_NAME_DOT, 1)
    if known_names and candidate in known_names:
        return candidate
    return candidate if TOOL_NAME_SAFE_SEP in llm_tool_name else llm_tool_name


def sanitize_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """清理 JSON Schema 以便兼容 OpenAI 与 Gemini 参数校验。"""
    if not schema:
        return {"type": "object", "properties": {}}
    cleaned: dict[str, Any] = {}
    for key, value in schema.items():
        if key in _UNSUPPORTED_GEMINI_KEYS:
            continue
        if isinstance(value, dict):
            cleaned[key] = _sanitize_dict_value(key, value)
        elif isinstance(value, list):
            cleaned[key] = [
                sanitize_json_schema(item) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            cleaned[key] = value
    if "type" not in cleaned and "properties" in cleaned:
        cleaned["type"] = "object"
    return cleaned


def _sanitize_dict_value(key: str, value: dict[str, Any]) -> dict[str, Any]:
    """递归清理嵌套 Schema 字典；保留 properties 下真实字段名。"""
    if key == "properties":
        return {
            prop_name: sanitize_json_schema(prop_schema) if isinstance(prop_schema, dict) else prop_schema
            for prop_name, prop_schema in value.items()
        }
    return sanitize_json_schema(value)


def mcp_tools_to_openai(tools: list[MCPToolSpec]) -> list[dict[str, Any]]:
    """将 MCPToolSpec 列表转换为 OpenAI / DeepSeek Function Calling schema。"""
    declarations: list[dict[str, Any]] = []
    for tool in tools:
        parameters = sanitize_json_schema(tool.input_schema)
        declarations.append(
            {
                "type": "function",
                "function": {
                    "name": normalize_tool_name(tool.name),
                    "description": tool.description or f"Call MCP tool {tool.name}",
                    "parameters": parameters,
                },
            }
        )
    return declarations


def mcp_tools_to_gemini(tools: list[MCPToolSpec]) -> list[genai_types.Tool]:
    """将 MCPToolSpec 列表转换为 google-genai Tool 声明列表。"""
    if not tools:
        return []
    declarations: list[genai_types.FunctionDeclaration] = []
    for tool in tools:
        parameters = sanitize_json_schema(tool.input_schema)
        declarations.append(
            genai_types.FunctionDeclaration(
                name=normalize_tool_name(tool.name),
                description=tool.description or f"Call MCP tool {tool.name}",
                parameters_json_schema=parameters,
            )
        )
    return [genai_types.Tool(function_declarations=declarations)]
