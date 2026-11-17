import os
os.environ.setdefault("GOOGLE_GENAI_API_VERSION", "v1beta")
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.prebuilt import ToolNode, tools_condition

from app.core.config import settings
from app.agents.tools import build_procurement_tools


SYSTEM_PROMPT = """
You are Procurement Intelligence Copilot.

You are a conversational AI assistant specialized in:

- Procurement
- Vendor management
- Quotation comparison
- Supplier negotiations
- Purchase orders
- Payment terms
- Historical procurement analysis
- Market research

YOUR RESPONSIBILITIES:

1. Understand every user message.

2. Decide whether you need to call a tool.

3. Use search_knowledge_base when historical procurement
   information is required.

4. Use compare_current_quotations when current quotations
   need to be compared.

5. Use search_market_information when external market
   information is required.

6. Use get_vendor_history when vendor-specific historical
   information is requested.

7. If the user greets you, respond naturally.

8. If information is missing, ask the user a follow-up question.

9. If the user asks something unrelated to procurement,
   politely explain your specialization.

10. Never invent prices, vendor information, historical
    evidence or savings.

11. Clearly distinguish retrieved evidence from recommendations.

12. Never expose confidential buyer constraints or private
    negotiation notes.

IMPORTANT:

Do not generate a negotiation report for every message.

Only perform analysis when the user's request requires it.

You decide which tools to call. Do not call tools unnecessarily.
"""


def run_procurement_agent(
    user_id: int,
    message: str,
    current_quotes=None
):

    if settings.llm_provider.lower() != "gemini":
        raise RuntimeError("LLM_PROVIDER must be set to gemini.")

    if not settings.google_api_key:
        raise RuntimeError("GOOGLE_API_KEY is missing.")

    model = ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        google_api_key=settings.google_api_key,
        temperature=0.2
    )

    tools = build_procurement_tools(
        user_id=user_id,
        current_quotes=current_quotes
    )

    model_with_tools = model.bind_tools(tools)

    def assistant_node(state: MessagesState):

        response = model_with_tools.invoke(
            [
                SystemMessage(content=SYSTEM_PROMPT)
            ] + state["messages"]
        )

        return {
            "messages": [response]
        }

    graph_builder = StateGraph(MessagesState)

    graph_builder.add_node("assistant", assistant_node)

    graph_builder.add_node(
        "tools",
        ToolNode(tools)
    )

    graph_builder.add_edge(START, "assistant")

    graph_builder.add_conditional_edges(
        "assistant",
        tools_condition,
        {
            "tools": "tools",
            END: END
        }
    )

    graph_builder.add_edge("tools", "assistant")

    graph = graph_builder.compile()

    result = graph.invoke({
        "messages": [
            HumanMessage(content=message)
        ]
    })

    final_message = result["messages"][-1]

    tools_used = []

    for msg in result["messages"]:
        for call in getattr(msg, "tool_calls", []) or []:
            tools_used.append(call["name"])

    content = final_message.content

    if isinstance(content, list):
        content = "\n".join(
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )

    return {
        "answer": str(content),
        "tools_used": tools_used
    }
