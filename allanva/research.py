"""Tavily web search using the user's own API key."""
import httpx

def search_web(query: str, api_key: str, max_results: int = 5) -> list[dict]:
    if not api_key:
        raise RuntimeError("Tavily key is not configured. Use /setup.")
    try:
        r = httpx.post(
            "https://api.tavily.com/search",
            json={"api_key": api_key, "query": query, "search_depth": "basic",
                  "max_results": max_results, "include_answer": True},
            timeout=30,
        )
        r.raise_for_status()
        data = r.json()
        results = []
        if data.get("answer"):
            results.append({"title": "Tavily summary", "url": "", "content": data["answer"]})
        for item in data.get("results", []):
            results.append({"title": item.get("title",""), "url": item.get("url",""),
                            "content": item.get("content","")})
        return results
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Web search failed: {exc}") from exc
