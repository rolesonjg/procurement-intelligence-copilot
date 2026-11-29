import json
import logging
import time

from langchain_core.tools import tool
from pydantic import Field

from app.rag.ingestion import retrieve
from app.services.quotation_engine import compare_quotations
from app.integrations.market_search import search_market


logger = logging.getLogger(__name__)


def _clean_text(value: str, field_name: str, max_length: int) -> str:
    """Validate model-provided text before passing it to external services."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be text.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty.")
    if len(cleaned) > max_length:
        raise ValueError(f"{field_name} exceeds the {max_length}-character limit.")
    return cleaned


def _has_retrieval_results(result) -> bool:
    """Treat common empty-result messages as no hits without logging document text."""
    if result is None:
        return False
    if isinstance(result, str):
        normalized = result.strip().lower()
        return bool(normalized) and not normalized.startswith(
            ("no relevant historical documents", "no historical information found")
        )
    return bool(result)


def build_procurement_tools(user_id: int, current_quotes=None):
    # Bind tools to the authenticated user's ID; never accept user_id from the LLM.
    quotes = current_quotes or []

    @tool
    def search_knowledge_base(
        query: str = Field(description="Search query for the user's ingested procurement documents", max_length=500)
    ) -> str:
        """Search the authenticated user's ingested procurement documents, including quotations,
        historical prices, vendor history, contracts, invoices and previous negotiations."""
        query = _clean_text(query, "query", 500)
        started = time.perf_counter()
        logger.info("RAG retrieval started tool=search_knowledge_base query_chars=%s", len(query))

        try:
            result = retrieve(query=query, user_id=user_id, limit=6)
        except Exception:
            logger.exception("RAG retrieval failed tool=search_knowledge_base")
            raise

        found = _has_retrieval_results(result)
        result_chars = len(result) if isinstance(result, str) else len(json.dumps(result, default=str))
        logger.info(
            "RAG retrieval completed tool=search_knowledge_base found=%s result_chars=%s duration_ms=%.1f",
            found, result_chars, (time.perf_counter() - started) * 1000,
        )

        if not found:
            return "No relevant ingested procurement documents were found for this query."
        return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)

    @tool
    def compare_current_quotations() -> str:
        """Compare current vendor quotations explicitly supplied in the chat request."""
        if not quotes:
            logger.info("Quotation comparison skipped reason=no_current_quotes")
            return "No current quotations are available. Search ingested records if the user asks about an uploaded document."

        started = time.perf_counter()
        logger.info("Quotation comparison started quote_count=%s", len(quotes))
        try:
            result = compare_quotations(quotes)
        except Exception:
            logger.exception("Quotation comparison failed")
            raise

        logger.info(
            "Quotation comparison completed quote_count=%s duration_ms=%.1f",
            len(quotes), (time.perf_counter() - started) * 1000,
        )
        return json.dumps(result, ensure_ascii=False, default=str)

    @tool
    def search_market_information(
        query: str = Field(description="Public market research query", max_length=500)
    ) -> str:
        """Search external market information for procurement prices, benchmarks and trends."""
        query = _clean_text(query, "query", 500)
        started = time.perf_counter()
        logger.info("Market search started query_chars=%s", len(query))
        try:
            market, sources = search_market(query)
            logger.info(
                "Market search completed source_count=%s duration_ms=%.1f",
                len(sources or []), (time.perf_counter() - started) * 1000,
            )
            return json.dumps(
                {"market_information": market, "sources": sources},
                ensure_ascii=False,
                default=str,
            )
        except Exception:
            logger.exception("Market search failed")
            return "Market search is temporarily unavailable. Please try again."

    @tool
    def get_vendor_history(
        vendor_name: str = Field(description="Vendor name", max_length=150),
        question: str = Field(description="Question about the vendor's ingested procurement history", max_length=500),
    ) -> str:
        """Search the authenticated user's ingested procurement documents for a vendor."""
        vendor_name = _clean_text(vendor_name, "vendor_name", 150)
        question = _clean_text(question, "question", 500)
        query = f"Vendor: {vendor_name}. Question: {question}"
        started = time.perf_counter()
        logger.info(
            "RAG retrieval started tool=get_vendor_history vendor_chars=%s question_chars=%s",
            len(vendor_name), len(question),
        )

        try:
            result = retrieve(query=query, user_id=user_id, limit=8)
        except Exception:
            logger.exception("RAG retrieval failed tool=get_vendor_history")
            raise

        found = _has_retrieval_results(result)
        result_chars = len(result) if isinstance(result, str) else len(json.dumps(result, default=str))
        logger.info(
            "RAG retrieval completed tool=get_vendor_history found=%s result_chars=%s duration_ms=%.1f",
            found, result_chars, (time.perf_counter() - started) * 1000,
        )

        if not found:
            return f"No ingested procurement information was found for {vendor_name}."
        return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)

    return [
        search_knowledge_base,
        compare_current_quotations,
        search_market_information,
        get_vendor_history,
    ]