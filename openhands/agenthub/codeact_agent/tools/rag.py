from litellm import ChatCompletionToolParam, ChatCompletionToolParamFunctionChunk

from openhands.agenthub.codeact_agent.tools.prompt import refine_prompt
from openhands.agenthub.codeact_agent.tools.security_utils import (
    RISK_LEVELS,
    SECURITY_RISK_DESC,
)
from openhands.llm.tool_names import SEARCH_KNOWLEDGE_BASE_TOOL_NAME

_DETAILED_RAG_DESCRIPTION = """Search a local or external knowledge base and return compact, relevant snippets.

Use this tool when you need factual context that is likely present in documentation, notes, logs, or other text sources.

Best practices:
* Keep the query specific (include error messages, function names, file names, or keywords).
* Prefer small `top_k` values (e.g. 3-8) to avoid overwhelming the context window.
* If available, use `source_filter` to constrain to specific directories or sources (e.g. ["docs/", "README"]).
* The returned result is summarized for LLM consumption; it is not a full document dump.
"""

_SHORT_RAG_DESCRIPTION = """Search a knowledge base and return relevant snippets. Use small `top_k` and narrow `source_filter` when possible."""


def create_rag_tool(use_short_description: bool = False) -> ChatCompletionToolParam:
    description = _SHORT_RAG_DESCRIPTION if use_short_description else _DETAILED_RAG_DESCRIPTION
    return ChatCompletionToolParam(
        type='function',
        function=ChatCompletionToolParamFunctionChunk(
            name=SEARCH_KNOWLEDGE_BASE_TOOL_NAME,
            description=refine_prompt(description),
            parameters={
                'type': 'object',
                'properties': {
                    'query': {
                        'type': 'string',
                        'description': refine_prompt('The search query.'),
                    },
                    'top_k': {
                        'type': 'integer',
                        'description': refine_prompt(
                            'Maximum number of results to return. Default is 5.'
                        ),
                        'minimum': 1,
                        'maximum': 20,
                    },
                    'source_filter': {
                        'type': 'array',
                        'items': {'type': 'string'},
                        'description': refine_prompt(
                            'Optional list of source/path filters. Only matching sources will be searched.'
                        ),
                    },
                    'security_risk': {
                        'type': 'string',
                        'description': SECURITY_RISK_DESC,
                        'enum': RISK_LEVELS,
                    },
                },
                'required': ['query'],
            },
        ),
    )

