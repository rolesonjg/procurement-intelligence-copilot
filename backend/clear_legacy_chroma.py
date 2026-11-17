import chromadb
from app.core.config import settings

client = chromadb.PersistentClient(path=settings.chroma_dir)

legacy_collections = [
    "procurement_knowledge",
    "procurement_documents"
]

for name in legacy_collections:
    try:
        client.delete_collection(name)
        print(f"Deleted old collection: {name}")
    except Exception:
        print(f"Collection not found: {name}")

print("Legacy ChromaDB cleanup completed.")