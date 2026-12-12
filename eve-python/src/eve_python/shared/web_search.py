"""Port of ``shared/web-search.ts``: the web search providers an agent can select."""

from typing import Final, Literal, NotRequired, TypedDict

WEB_SEARCH_FALLBACK_PROVIDERS: Final = ("exa", "parallel", "browserbase", "tako")
"""Web search providers that AI Gateway runs for any Gateway model."""

WEB_SEARCH_PROVIDERS: Final = (*WEB_SEARCH_FALLBACK_PROVIDERS, "native")
"""Web search providers available through AI Gateway. ``native`` is the model vendor's own
hosted search, which only some vendors' models have."""

WebSearchFallbackProvider = Literal["exa", "parallel", "browserbase", "tako"]
WebSearchProvider = Literal["exa", "parallel", "browserbase", "tako", "native"]


class WebSearchSelection(TypedDict):
    """The search an agent selected, and what a model the provider can't serve uses instead."""

    provider: WebSearchProvider
    fallback: NotRequired[WebSearchFallbackProvider]
    """Used when ``provider`` can't serve the model; without it, the model gets no web search."""
