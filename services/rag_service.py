"""RAG 서비스.

인시던트 조치 이력을 벡터 DB에 인덱싱하고,
새 분석 시 유사한 과거 이력을 검색하여 AI 프롬프트 컨텍스트로 변환한다.
"""
from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)

# ── 지연 초기화 — 실제 호출 시점에 모델 로드 (첫 실행 시 다운로드 블로킹 방지) ──
_model = None
_model_load_attempted = False

# ── ChromaDB 래퍼 가용성 확인 ─────────────────────────────────────────────────
try:
    from db.vector_store import upsert_incident, query_similar, get_count
    _store_available = True
except Exception as _e:
    _store_available = False
    logger.warning("[RAGService] VectorStore 사용 불가 (%s)", _e)


def _ensure_model() -> bool:
    """SentenceTransformer 모델을 처음 필요할 때 로드한다. 성공 여부를 반환한다."""
    global _model, _model_load_attempted
    if _model is not None:
        return True
    if _model_load_attempted:
        return False
    _model_load_attempted = True
    try:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer("paraphrase-multilingual-mpnet-base-v2")
        logger.info("[RAGService] SentenceTransformer 모델 로드 완료")
        return True
    except Exception as _e:
        logger.warning("[RAGService] sentence-transformers 사용 불가 — RAG 비활성화 (%s)", _e)
        return False


def _collection_has_docs() -> bool:
    """ChromaDB 컬렉션에 문서가 1건 이상 있는지 확인한다."""
    if not _store_available:
        return False
    try:
        return get_count() > 0
    except Exception:
        return False

# 코사인 거리 임계값: 이 값 미만인 결과만 반환 (유사도 약 60% 이상)
_DISTANCE_THRESHOLD = 0.4


def _build_embed_text(analysis: dict, resolution: str) -> str:
    """임베딩할 텍스트를 조합한다.

    title + cause + impact + affected_components + resolution 조합.
    새 쿼리(resolution 없음)와 의미 공간을 최대한 공유하기 위해
    resolution을 마지막에 배치한다.

    Args:
        analysis: AI 분석 결과 딕셔너리 (9개 필드)
        resolution: 운영자가 입력한 실제 조치 내용
    Returns:
        임베딩할 텍스트 문자열
    """
    components = ", ".join(analysis.get("affected_components") or [])
    return (
        f"장애 제목: {analysis.get('title', '')}\n"
        f"근본 원인: {analysis.get('cause', '')}\n"
        f"영향 범위: {analysis.get('impact', '')}\n"
        f"영향 컴포넌트: {components}\n"
        f"조치 내용: {resolution}"
    )


def _build_query_text(analysis: dict) -> str:
    """유사도 검색용 쿼리 텍스트를 조합한다.

    저장 시와 동일한 필드 구조를 사용하되 resolution은 제외한다
    (새 인시던트는 아직 조치 내용이 없으므로).

    Args:
        analysis: 1차 AI 분석 결과 딕셔너리
    Returns:
        쿼리 텍스트 문자열
    """
    components = ", ".join(analysis.get("affected_components") or [])
    return (
        f"장애 제목: {analysis.get('title', '')}\n"
        f"근본 원인: {analysis.get('cause', '')}\n"
        f"영향 범위: {analysis.get('impact', '')}\n"
        f"영향 컴포넌트: {components}"
    )


def index_resolution(incident_id: str, analysis: dict, resolution: str,
                     log_filename: str, ai_provider: str, created_at: str,
                     resolver_role: str = "", resolved_at: str = "",
                     guide_links: list | None = None):
    """운영자 조치 결과를 벡터 DB에 인덱싱한다.

    Args:
        incident_id: 인시던트 UUID (SQLite PK와 동일)
        analysis: AI 분석 결과 딕셔너리
        resolution: 운영자가 실제로 조치한 내용
        log_filename: 원본 로그 파일명
        ai_provider: 사용한 AI 제공사
        created_at: 인시던트 생성 시각 (ISO 8601)
        resolver_role: 조치자 구분 (IT담당자 등)
        resolved_at: 등록 일시 (YYYY-MM-DD HH:MM)
        guide_links: 참고문서 리스트 [{name: str, url: str}, ...]
    """
    if not _store_available or not _ensure_model():
        logger.info("[RAGService] 비활성화 — 인덱싱 스킵 (%s)", incident_id)
        return

    embed_text = _build_embed_text(analysis, resolution)
    embedding = _model.encode(embed_text).tolist()

    # ChromaDB 메타데이터는 str/int/float/bool만 허용 — 리스트는 JSON 직렬화
    metadata = {
        "incident_id": incident_id,
        "title": analysis.get("title", ""),
        "cause": analysis.get("cause", ""),
        "resolution": resolution,
        "severity": analysis.get("severity", ""),
        "affected_components": json.dumps(
            analysis.get("affected_components") or [], ensure_ascii=False
        ),
        "log_filename": log_filename,
        "ai_provider": ai_provider,
        "created_at": created_at,
        "resolver_role": resolver_role,
        "resolved_at": resolved_at,
        "guide_url": json.dumps(guide_links or [], ensure_ascii=False),
    }

    upsert_incident(incident_id, embedding, embed_text, metadata)
    logger.info("[RAGService] 인덱싱 완료: %s", incident_id)


def search_similar_context(query_analysis: dict,
                           exclude_id: str | None = None,
                           n_results: int = 3) -> str | None:
    """1차 분석 결과를 기반으로 유사한 과거 조치 이력을 검색한다.

    임계값(distance < 0.4) 이상의 유사 이력이 없으면 None을 반환한다.

    Args:
        query_analysis: 새 인시던트의 1차 AI 분석 결과
        exclude_id: 검색 결과에서 제외할 incident_id
        n_results: 최대 반환 건수
    Returns:
        프롬프트 주입용 컨텍스트 문자열 또는 None (유사 이력 없음)
    """
    if not _store_available or not _collection_has_docs() or not _ensure_model():
        return None

    query_text = _build_query_text(query_analysis)
    query_embedding = _model.encode(query_text).tolist()
    hits = query_similar(query_embedding, n_results=n_results, exclude_id=exclude_id)

    filtered = [h for h in hits if h["distance"] < _DISTANCE_THRESHOLD]
    if not filtered:
        return None

    return _format_rag_context(filtered)


def _format_rag_context(hits: list[dict]) -> str:
    """검색 결과를 AI 프롬프트 삽입용 텍스트 블록으로 변환한다.

    Args:
        hits: query_similar()가 반환한 결과 리스트
    Returns:
        "[과거 유사 장애 조치 이력]\n--- 사례 N ... ---\n..." 형태의 문자열
    """
    lines = ["[과거 유사 장애 조치 이력]"]
    for i, hit in enumerate(hits, 1):
        meta = hit["metadata"]
        similarity_pct = round((1 - hit["distance"]) * 100)
        try:
            comps = ", ".join(json.loads(meta.get("affected_components", "[]")))
        except (json.JSONDecodeError, TypeError):
            comps = meta.get("affected_components", "")

        lines.append(
            f"\n--- 사례 {i} (유사도 {similarity_pct}%) ---\n"
            f"제목: {meta.get('title', '')}\n"
            f"원인: {meta.get('cause', '')}\n"
            f"영향 컴포넌트: {comps}\n"
            f"실제 조치 내용: {meta.get('resolution', '')}\n"
            f"심각도: {meta.get('severity', '')}"
        )
    return "\n".join(lines)


def search_similar_incidents(query_analysis: dict,
                             exclude_id: str | None = None,
                             n_results: int = 3) -> list[dict] | None:
    """1차 분석 결과를 기반으로 유사한 과거 인시던트를 검색한다.

    UI 표시용 딕셔너리 리스트를 반환한다.
    임계값(distance < 0.4) 이상의 유사 이력이 없으면 None을 반환한다.

    Args:
        query_analysis: 새 인시던트의 AI 분석 결과
        exclude_id: 검색 결과에서 제외할 incident_id
        n_results: 최대 반환 건수
    Returns:
        [{incident_id, title, cause, resolution, severity,
          affected_components, similarity_pct, created_at}, ...] 또는 None
    """
    if not _store_available or not _collection_has_docs() or not _ensure_model():
        return None

    query_text = _build_query_text(query_analysis)
    query_embedding = _model.encode(query_text).tolist()
    hits = query_similar(query_embedding, n_results=n_results, exclude_id=exclude_id)

    filtered = [h for h in hits if h["distance"] < _DISTANCE_THRESHOLD]
    if not filtered:
        return None

    result = []
    for hit in filtered:
        meta = hit["metadata"]
        try:
            comps = json.loads(meta.get("affected_components", "[]"))
        except (json.JSONDecodeError, TypeError):
            comps = []
        # guide_url에는 JSON 배열이 저장됨 — 파싱하여 리스트로 반환
        raw_guide = meta.get("guide_url", "[]")
        try:
            guide_links = json.loads(raw_guide) if raw_guide else []
            if not isinstance(guide_links, list):
                guide_links = [{"name": "", "url": raw_guide}] if raw_guide else []
        except (json.JSONDecodeError, TypeError):
            guide_links = [{"name": "", "url": raw_guide}] if raw_guide else []

        result.append({
            "incident_id":    meta.get("incident_id", ""),
            "title":          meta.get("title", ""),
            "cause":          meta.get("cause", ""),
            "resolution":     meta.get("resolution", ""),
            "severity":       meta.get("severity", ""),
            "affected_components": comps,
            "similarity_pct": round((1 - hit["distance"]) * 100),
            "created_at":     meta.get("created_at", ""),
            "resolver_role":  meta.get("resolver_role", ""),
            "resolved_at":    meta.get("resolved_at", ""),
            "guide_links":    guide_links,
        })
    return result or None


def is_available() -> bool:
    """RAG 서비스 가용 여부를 반환한다.

    Returns:
        sentence-transformers와 ChromaDB 모두 초기화된 경우 True
    """
    return _model is not None and _store_available
