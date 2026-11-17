from app.core.config import settings


def generate_text(prompt: str) -> str:

    provider = settings.llm_provider.lower()

    if provider != "gemini":
        raise RuntimeError(
            f"LLM provider is '{provider}', not 'gemini'. "
            "Check your LLM_PROVIDER setting."
        )

    if not settings.google_api_key:
        raise RuntimeError(
            "Google API key is missing. Check GOOGLE_API_KEY in .env."
        )

    try:
        from langchain_google_genai import ChatGoogleGenerativeAI

        model = ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            google_api_key=settings.google_api_key,
            temperature=0.25
        )

        response = model.invoke(prompt)

        content = response.content

        if isinstance(content, str):
            result = content
        else:
            result = str(content)

        if not result.strip():
            raise RuntimeError("Gemini returned an empty response.")

        return result

    except Exception as exc:
        raise RuntimeError(
            f"Gemini generation failed: {type(exc).__name__}: {exc}"
        ) from exc