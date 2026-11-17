from app.core.config import settings
import chromadb


def get_user_collection_name(user_id: int) -> str:
    return f"procurement_user_{user_id}"


def ingest_text(
    text: str,
    document_id: str,
    owner_id: int,
    metadata=None
):
    client = chromadb.PersistentClient(path=settings.chroma_dir)

    collection = client.get_or_create_collection(
        get_user_collection_name(owner_id)
    )

    chunks = [
        text[i:i + 1200]
        for i in range(0, len(text), 1000)
    ] or [""]

    collection.upsert(
        ids=[f"{document_id}-{i}" for i in range(len(chunks))],
        documents=chunks,
        metadatas=[
            {
                **(metadata or {}),
                "owner_id": int(owner_id),
                "document_id": document_id,
                "chunk": i
            }
            for i in range(len(chunks))
        ]
    )

    return {
        "status": "INGESTED",
        "chunks": len(chunks)
    }


def retrieve(query: str, user_id: int, limit: int = 6):
    try:
        client = chromadb.PersistentClient(path=settings.chroma_dir)

        collection = client.get_or_create_collection(
            get_user_collection_name(user_id)
        )

        count = collection.count()

        if count == 0:
            return ""

        result = collection.query(
            query_texts=[query],
            n_results=min(limit, count),
            where={"owner_id": int(user_id)}
        )

        documents = result.get("documents", [[]])[0]

        return "\n\n".join(documents)

    except Exception:
        return ""


def delete_user_collection(user_id: int):
    client = chromadb.PersistentClient(path=settings.chroma_dir)

    collection_name = get_user_collection_name(user_id)

    try:
        client.delete_collection(collection_name)
        return True
    except Exception:
        return False
