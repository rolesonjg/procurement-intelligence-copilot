import json

from langchain_core.tools import tool
from pydantic import Field

from app.rag.ingestion import retrieve
from app.services.quotation_engine import compare_quotations
from app.integrations.market_search import search_market


def _clean_text(value: str, field_name: str, max_length: int) -> str:
    """Validate user/model-provided text before passing it to external services."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be text.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty.")
    if len(cleaned) > max_length:
        raise ValueError(f"{field_name} exceeds the {max_length}-character limit.")
    return cleaned


def build_procurement_tools(user_id: int, current_quotes=None):

    # Bind this tool set to the authenticated user's ID. Never accept user_id from the LLM.
    quotes = current_quotes or []

    @tool
    def search_knowledge_base(
        query: str = Field(description="Historical procurement search query", max_length=500)
    ) -> str:
        """
        Search the user's previously approved procurement documents.

        Use for historical prices, vendor history, payment terms,
        contracts, invoices and previous negotiations.
        """

        query = _clean_text(query, "query", 500)
        result = retrieve(
            query=query,
            user_id=user_id,
            limit=6
        )

        if not result:
            return "No relevant historical documents were found."

        return result

    @tool
    def compare_current_quotations() -> str:
        """
        Compare the current vendor quotations supplied by the user.
        Use when the user asks to compare or evaluate quotations.
        """

        if not quotes:
            return "No current quotations are available. Ask the user to upload quotations."

        result = compare_quotations(quotes)

        return json.dumps(result, default=str)

    @tool
    def search_market_information(
        query: str = Field(description="Public market research query", max_length=500)
    ) -> str:
        """
        Search external market information for procurement
        prices, benchmarks and market trends.
        """

        try:
            query = _clean_text(query, "query", 500)
            market, sources = search_market(query)

            return json.dumps({
                "market_information": market,
                "sources": sources
            }, default=str)

        except Exception as exc:
            return f"Market search failed: {str(exc)}"

    @tool
    def get_vendor_history(
        vendor_name: str = Field(description="Vendor name", max_length=150),
        question: str = Field(description="Question about the vendor's history", max_length=500),
    ) -> str:
        """
        Search historical procurement documents for information
        about a particular vendor.
        """

        vendor_name = _clean_text(vendor_name, "vendor_name", 150)
        question = _clean_text(question, "question", 500)
        result = retrieve(
            query=f"Vendor: {vendor_name}. Question: {question}",
            user_id=user_id,
            limit=8
        )

        if not result:
            return f"No historical information found for {vendor_name}."

        return result

    return [
        search_knowledge_base,
        compare_current_quotations,
        search_market_information,
        get_vendor_history
    ]