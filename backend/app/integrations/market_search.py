from app.core.config import settings

def search_market(query: str):
    if not settings.tavily_api_key: return "",[]
    try:
        from tavily import TavilyClient
        result=TavilyClient(api_key=settings.tavily_api_key).search(query=query,search_depth="basic",max_results=5)
        items=result.get("results",[])
        context="\n".join(f"Source: {x.get('url')}\nTitle: {x.get('title')}\nContent: {x.get('content','')}" for x in items)
        sources=[{"title":x.get("title"),"url":x.get("url"),"content":x.get("content","")[:500]} for x in items]
        return context,sources
    except Exception as exc: return f"Market search unavailable: {type(exc).__name__}",[]
