"""ChromaDB 벡터 스토어 래퍼.

인시던트 조치 이력의 임베딩을 영속적으로 저장하고
코사인 유사도 기반 검색을 제공한다.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

CHROMA_PATH = "./chroma_db"
COLLECTION_NAME = "incident_resolutions"

_client = None
_collection = None


def _get_collection():
    """싱글턴 ChromaDB 컬렉션을 반환한다. 첫 호출 시 초기화한다."""
    global _client, _collection
    if _collection is None:
        import chromadb
        _client = chromadb.PersistentClient(path=CHROMA_PATH)
        _collection = _client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
        logger.info("[VectorStore] ChromaDB 초기화 완료 (path=%s, count=%d)",
                    CHROMA_PATH, _collection.count())
    return _collection


def upsert_incident(incident_id: str, embedding: list[float],
                    embed_text: str, metadata: dict):
    """인시던트 임베딩을 저장한다. 이미 존재하면 덮어쓴다.

    Args:
        incident_id: SQLite의 incident_reports.id와 동일한 값 (ChromaDB 고유 ID)
        embedding: SentenceTransformer가 생성한 768차원 벡터
        embed_text: 임베딩한 원문 텍스트
        metadata: 검색 후 컨텍스트 구성에 필요한 필드 딕셔너리
    """
    col = _get_collection()
    col.upsert(
        ids=[incident_id],
        embeddings=[embedding],
        documents=[embed_text],
        metadatas=[metadata],
    )
    logger.debug("[VectorStore] upsert 완료: %s", incident_id)


def query_similar(embedding: list[float], n_results: int = 3,
                  exclude_id: str | None = None) -> list[dict]:
    """코사인 유사도가 높은 인시던트를 최대 n_results개 반환한다.

    Args:
        embedding: 쿼리 벡터 (768차원)
        n_results: 반환할 최대 결과 수
        exclude_id: 결과에서 제외할 incident_id (자기 자신 제외용)
    Returns:
        [{"metadata": {...}, "distance": float, "document": str}, ...] 형태의 리스트.
        distance는 코사인 거리 (0=동일, 2=반대방향). 낮을수록 유사도 높음.
    """
    col = _get_collection()
    count = col.count()
    if count == 0:
        return []

    fetch_n = min(n_results + (1 if exclude_id else 0), count)

    results = col.query(
        query_embeddings=[embedding],
        n_results=fetch_n,
        include=["metadatas", "distances", "documents"],
    )

    hits = []
    for i, meta in enumerate(results["metadatas"][0]):
        if meta.get("incident_id") == exclude_id:
            continue
        hits.append({
            "metadata": meta,
            "distance": results["distances"][0][i],
            "document": results["documents"][0][i],
        })
        if len(hits) >= n_results:
            break
    return hits


def get_count() -> int:
    """컬렉션에 저장된 문서 수를 반환한다.

    Returns:
        저장된 인시던트 임베딩 수
    """
    try:
        return _get_collection().count()
    except Exception:
        return 0


def list_all() -> list[dict]:
    """인덱싱된 모든 인시던트 메타데이터를 최신순으로 반환한다.

    Returns:
        메타데이터 딕셔너리 리스트 (비어있으면 [])
    """
    col = _get_collection()
    if col.count() == 0:
        return []
    result = col.get(include=["metadatas"])
    metas = result.get("metadatas") or []
    return sorted(metas, key=lambda m: m.get("created_at", ""), reverse=True)


def delete_incident(incident_id: str):
    """ChromaDB에서 인시던트 임베딩을 삭제한다.

    Args:
        incident_id: 삭제할 인시던트 UUID (ChromaDB id와 동일)
    """
    _get_collection().delete(ids=[incident_id])
    logger.debug("[VectorStore] delete 완료: %s", incident_id)


def reset_collection() -> int:
    """컬렉션의 모든 임베딩을 삭제한다. SQLite의 조치 이력 데이터는 영향받지 않는다.

    Returns:
        삭제 전 저장되어 있던 문서 수
    """
    col = _get_collection()
    ids = col.get(include=[])["ids"]
    if ids:
        col.delete(ids=ids)
    logger.info("[VectorStore] 컬렉션 초기화 완료 (삭제된 문서 수: %d)", len(ids))
    return len(ids)
