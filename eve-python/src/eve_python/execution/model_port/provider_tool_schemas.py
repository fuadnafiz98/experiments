"""Port of ``execution/model-port/provider-tool-schemas.ts``: output schemas of web search tools."""

from typing import Final

from eve_python.shared.json import JsonObject

WEB_SEARCH_TOOL_NAME: Final = "web_search"

WEB_SEARCH_OPENAI_OUTPUT_SCHEMA: Final[JsonObject] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "additionalProperties": False,
    "properties": {
        "action": {
            "oneOf": [
                {
                    "additionalProperties": False,
                    "properties": {
                        "queries": {
                            "items": {"type": "string"},
                            "type": "array",
                        },
                        "query": {"type": "string"},
                        "type": {
                            "const": "search",
                            "type": "string",
                        },
                    },
                    "required": ["type"],
                    "type": "object",
                },
                {
                    "additionalProperties": False,
                    "properties": {
                        "type": {
                            "const": "openPage",
                            "type": "string",
                        },
                        "url": {
                            "anyOf": [{"type": "string"}, {"type": "null"}],
                        },
                    },
                    "required": ["type"],
                    "type": "object",
                },
                {
                    "additionalProperties": False,
                    "properties": {
                        "pattern": {
                            "anyOf": [{"type": "string"}, {"type": "null"}],
                        },
                        "type": {
                            "const": "findInPage",
                            "type": "string",
                        },
                        "url": {
                            "anyOf": [{"type": "string"}, {"type": "null"}],
                        },
                    },
                    "required": ["type"],
                    "type": "object",
                },
            ],
        },
        "sources": {
            "items": {
                "oneOf": [
                    {
                        "additionalProperties": False,
                        "properties": {
                            "type": {
                                "const": "url",
                                "type": "string",
                            },
                            "url": {"type": "string"},
                        },
                        "required": ["type", "url"],
                        "type": "object",
                    },
                    {
                        "additionalProperties": False,
                        "properties": {
                            "name": {"type": "string"},
                            "type": {
                                "const": "api",
                                "type": "string",
                            },
                        },
                        "required": ["type", "name"],
                        "type": "object",
                    },
                ],
            },
            "type": "array",
        },
    },
    "type": "object",
}

WEB_SEARCH_ANTHROPIC_OUTPUT_SCHEMA: Final[JsonObject] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "items": {
        "additionalProperties": False,
        "properties": {
            "encryptedContent": {"type": "string"},
            "pageAge": {
                "anyOf": [{"type": "string"}, {"type": "null"}],
            },
            "title": {
                "anyOf": [{"type": "string"}, {"type": "null"}],
            },
            "type": {
                "const": "web_search_result",
                "type": "string",
            },
            "url": {"type": "string"},
        },
        "required": ["url", "title", "pageAge", "encryptedContent", "type"],
        "type": "object",
    },
    "type": "array",
}

WEB_SEARCH_GOOGLE_OUTPUT_SCHEMA: Final[JsonObject] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "additionalProperties": False,
    "properties": {},
    "type": "object",
}

WEB_SEARCH_EXA_OUTPUT_SCHEMA: Final[JsonObject] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "anyOf": [
        {
            "properties": {
                "costDollars": {
                    "additionalProperties": False,
                    "properties": {
                        "search": {
                            "additionalProperties": {"type": "number"},
                            "type": "object",
                        },
                        "total": {"type": "number"},
                    },
                    "type": "object",
                },
                "requestId": {"type": "string"},
                "resolvedSearchType": {"type": "string"},
                "results": {
                    "items": {
                        "properties": {
                            "author": {
                                "anyOf": [{"type": "string"}, {"type": "null"}],
                            },
                            "entities": {
                                "items": {
                                    "properties": {
                                        "id": {"type": "string"},
                                        "properties": {"type": "object"},
                                        "type": {"type": "string"},
                                        "version": {"type": "number"},
                                    },
                                    "required": ["id", "type", "version", "properties"],
                                    "type": "object",
                                },
                                "type": "array",
                            },
                            "extras": {
                                "additionalProperties": False,
                                "properties": {
                                    "imageLinks": {
                                        "items": {"type": "string"},
                                        "type": "array",
                                    },
                                    "links": {
                                        "items": {"type": "string"},
                                        "type": "array",
                                    },
                                },
                                "type": "object",
                            },
                            "favicon": {
                                "anyOf": [{"type": "string"}, {"type": "null"}],
                            },
                            "highlightScores": {
                                "items": {"type": "number"},
                                "type": "array",
                            },
                            "highlights": {
                                "items": {"type": "string"},
                                "type": "array",
                            },
                            "id": {"type": "string"},
                            "image": {
                                "anyOf": [{"type": "string"}, {"type": "null"}],
                            },
                            "publishedDate": {
                                "anyOf": [{"type": "string"}, {"type": "null"}],
                            },
                            "score": {
                                "anyOf": [{"type": "number"}, {"type": "null"}],
                            },
                            "subpages": {
                                "items": {},
                                "type": "array",
                            },
                            "summary": {"type": "string"},
                            "text": {"type": "string"},
                            "title": {
                                "anyOf": [{"type": "string"}, {"type": "null"}],
                            },
                            "url": {"type": "string"},
                        },
                        "required": ["url", "id"],
                        "type": "object",
                    },
                    "type": "array",
                },
                "searchTime": {"type": "number"},
                "searchType": {"type": "string"},
            },
            "required": ["requestId", "results"],
            "type": "object",
        },
        {
            "additionalProperties": False,
            "properties": {
                "error": {
                    "enum": [
                        "api_error",
                        "rate_limit",
                        "timeout",
                        "invalid_input",
                        "configuration_error",
                        "execution_error",
                        "unknown",
                    ],
                    "type": "string",
                },
                "message": {"type": "string"},
                "statusCode": {"type": "number"},
            },
            "required": ["error", "message"],
            "type": "object",
        },
    ],
}

WEB_SEARCH_PARALLEL_OUTPUT_SCHEMA: Final[JsonObject] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "anyOf": [
        {
            "additionalProperties": False,
            "properties": {
                "results": {
                    "items": {
                        "additionalProperties": False,
                        "properties": {
                            "excerpt": {"type": "string"},
                            "publishDate": {
                                "anyOf": [{"type": "string"}, {"type": "null"}],
                            },
                            "relevanceScore": {"type": "number"},
                            "title": {"type": "string"},
                            "url": {"type": "string"},
                        },
                        "required": ["url", "title", "excerpt"],
                        "type": "object",
                    },
                    "type": "array",
                },
                "searchId": {"type": "string"},
            },
            "required": ["searchId", "results"],
            "type": "object",
        },
        {
            "additionalProperties": False,
            "properties": {
                "error": {
                    "enum": [
                        "api_error",
                        "rate_limit",
                        "timeout",
                        "invalid_input",
                        "configuration_error",
                        "unknown",
                    ],
                    "type": "string",
                },
                "message": {"type": "string"},
                "statusCode": {"type": "number"},
            },
            "required": ["error", "message"],
            "type": "object",
        },
    ],
}
