import json
import logging
from functools import lru_cache

from sentence_transformers import SentenceTransformer
from sqlalchemy import create_engine, text as sql_text

from app.core.config import settings

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


# Normalize PostgreSQL URL for psycopg 3
database_url = settings.database_url

if database_url.startswith("postgresql://"):
    database_url = database_url.replace(
        "postgresql://", "postgresql+psycopg://", 1
    )
elif database_url.startswith("postgres://"):
    database_url = database_url.replace(
        "postgres://", "postgresql+psycopg://", 1
    )

engine = create_engine(
    database_url,
    pool_pre_ping=True,
    connect_args={
        "options": "-c search_path=public,extensions"
    }
)


@lru_cache(maxsize=1)
def get_embedding_model():
    return SentenceTransformer(EMBEDDING_MODEL)


def generate_embedding(content: str) -> list[float]:
    model = get_embedding_model()

    return model.encode(
        content,
        normalize_embeddings=True
    ).tolist()


def split_text(content: str, chunk_size=1200, overlap=200):
    chunks = []
    start = 0

    while start < len(content):
        chunks.append(content[start:start + chunk_size])
        start += chunk_size - overlap

    return chunks


def ingest_text(
    content: str,
    document_id: str,
    owner_id: int,
    metadata=None
):
    chunks = split_text(content)

    if not chunks:
        raise ValueError("Cannot ingest an empty document.")

    metadata = metadata or {}

    delete_query = sql_text("""
        DELETE FROM procurement_document_chunks
        WHERE user_id = :user_id
        AND document_id = :document_id
    """)

    insert_query = sql_text("""
        INSERT INTO procurement_document_chunks (
            id, user_id, document_id,
            content, metadata, embedding
        )
        VALUES (
            :id, :user_id, :document_id,
            :content,
            CAST(:metadata AS JSONB),
            CAST(:embedding AS extensions.vector)
        )
        ON CONFLICT (id)
        DO UPDATE SET
            content = EXCLUDED.content,
            metadata = EXCLUDED.metadata,
            embedding = EXCLUDED.embedding
    """)

    with engine.begin() as connection:

        connection.execute(
            delete_query,
            {
                "user_id": owner_id,
                "document_id": document_id
            }
        )

        for index, chunk in enumerate(chunks):

            embedding = generate_embedding(chunk)

            chunk_metadata = {
                **metadata,
                "owner_id": owner_id,
                "document_id": document_id,
                "chunk": index
            }

            connection.execute(
                insert_query,
                {
                    "id": f"{document_id}-{index}",
                    "user_id": owner_id,
                    "document_id": document_id,
                    "content": chunk,
                    "metadata": json.dumps(
                        chunk_metadata,
                        default=str
                    ),
                    "embedding": str(embedding)
                }
            )

    return {
        "status": "INGESTED",
        "chunks": len(chunks)
    }


def retrieve(query: str, user_id: int, limit: int = 6):

    query_embedding = generate_embedding(query)

    search_query = sql_text("""
        SELECT
            content,
            metadata,
            embedding <=> CAST(
                :query_embedding AS extensions.vector
            ) AS distance
        FROM procurement_document_chunks
        WHERE user_id = :user_id
        ORDER BY embedding <=> CAST(
            :query_embedding AS extensions.vector
        )
        LIMIT :limit
    """)

    with engine.connect() as connection:

        results = connection.execute(
            search_query,
            {
                "query_embedding": str(query_embedding),
                "user_id": user_id,
                "limit": limit
            }
        ).fetchall()

    if not results:
        return ""

    return "\n\n".join(
        f"Document Content:\n{row.content}\n"
        f"Metadata:\n{json.dumps(row.metadata, default=str)}"
        for row in results
    )


def delete_user_collection(user_id: int):

    with engine.begin() as connection:

        connection.execute(
            sql_text("""
                DELETE FROM procurement_document_chunks
                WHERE user_id = :user_id
            """),
            {"user_id": user_id}
        )

    return True