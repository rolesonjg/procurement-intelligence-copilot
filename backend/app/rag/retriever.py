import chromadb


def retrieve(
    query: str,
    chroma_dir: str,
    user_id: int,
    k: int = 4
):
    try:
        collection_name = f"procurement_user_{user_id}"

        client = chromadb.PersistentClient(path=chroma_dir)

        collection = client.get_or_create_collection(
            collection_name
        )

        count = collection.count()

        if count == 0:
            return []

        result = collection.query(
            query_texts=[query],
            n_results=min(k, count),
            where={"owner_id": int(user_id)}
        )

        docs = result.get("documents", [[]])[0]

        return [
            {
                "text": doc,
                "source": "uploaded_document"
            }
            for doc in docs
        ]

    except Exception:
        return []
