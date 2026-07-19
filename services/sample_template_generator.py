from __future__ import annotations
import io

from docx import Document
from docx.shared import Pt

# KB 폰트명 (report_file_generator_new.py와 동일 — docx는 폰트 파일이 아니라 이름만 참조)
_KBFG_NAME = "KBFGText"

# 보고서 본문 — incidents.analysis_result 필드
REPORT_BODY_FIELDS: list[tuple[str, str]] = [
    ("title", "제목"),
    ("summary", "요약"),
    ("severity", "심각도"),
    ("error_type", "오류 유형"),
    ("incident_time", "발생 시각"),
    ("error_location", "오류 위치"),
    ("cause", "원인"),
    ("evidence", "근거"),
    ("affected_components", "영향받은 컴포넌트"),
    ("impact", "영향 범위"),
    ("priority_actions", "즉시 조치 사항"),
    ("recommendation", "권고 사항"),
]

# 참고: 유사 과거 사례 — rag_context[] 1건 예시 구조
RAG_CONTEXT_FIELDS: list[tuple[str, str]] = [
    ("rag_context.title", "유사 사례 제목"),
    ("rag_context.cause", "유사 사례 원인"),
    ("rag_context.resolution", "유사 사례 조치 내용"),
    ("rag_context.severity", "유사 사례 심각도"),
    ("rag_context.created_at", "유사 사례 발생 시각"),
    ("rag_context.resolved_at", "유사 사례 조치 완료 시각"),
    ("rag_context.guide_links", "참고 문서 링크"),
]

# 메타 정보 — incidents 테이블의 기타 컬럼
META_FIELDS: list[tuple[str, str]] = [
    ("log_filename", "로그 파일명"),
    ("ai_provider", "분석에 사용된 AI"),
    ("created_at", "분석 생성 시각"),
    ("server_metrics", "서버 지표"),
]

# 데이터 계약 전체(23개) — report_type_analyzer_new.py/report_content_filler_new.py가
# "양식이 이 중 무엇을 쓰는지"를 분석·채우기의 고정 기준(캐노니컬 필드)으로 그대로 가져다 쓴다.
CANONICAL_FIELDS: list[tuple[str, str]] = REPORT_BODY_FIELDS + RAG_CONTEXT_FIELDS + META_FIELDS

_TITLE = "장애원인 분석 보고서"


def _placeholder(field: str) -> str:
    """필드명을 {{field}} 플레이스홀더 문자열로 변환한다.

    Args:
        field: 필드명 (예: title, rag_context.title)
    Returns:
        "{{field}}" 형태의 문자열
    """
    return "{{" + field + "}}"


def generate_sample_template_md() -> str:
    """analysis_result·rag_context·메타 정보 전체 필드를 담은 마크다운 스타터 템플릿을 생성한다.

    Returns:
        마크다운 텍스트
    """
    # report_file_generator_new.py는 label_text로 문단을 검색해 채우므로 장식용 섹션
    # 제목이 섞여도 밀리지 않는다. 다만 스타터 템플릿은 단순함을 위해 순수
    # "레이블: 값" 목록만 남긴다.
    lines = [_TITLE, ""]

    for field, label in REPORT_BODY_FIELDS + RAG_CONTEXT_FIELDS + META_FIELDS:
        lines.append(f"{label}: {_placeholder(field)}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def generate_sample_template_docx() -> bytes:
    """analysis_result·rag_context·메타 정보 전체 필드를 담은 docx 스타터 템플릿을 생성한다.
    실제 보고서와 동일한 KBFGText 폰트를 적용해 시각적 일관성을 유지한다.

    Returns:
        docx 파일 바이트
    """
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def _apply_font(run):
        run.font.name = _KBFG_NAME
        rpr = run._r.get_or_add_rPr()
        rFonts = OxmlElement('w:rFonts')
        rFonts.set(qn('w:ascii'), _KBFG_NAME)
        rFonts.set(qn('w:hAnsi'), _KBFG_NAME)
        rFonts.set(qn('w:eastAsia'), _KBFG_NAME)
        rpr.insert(0, rFonts)

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = _KBFG_NAME
    try:
        normal.element.rPr.rFonts.set(qn('w:eastAsia'), _KBFG_NAME)
    except Exception:
        pass
    heading = doc.add_heading(_TITLE, level=1)
    for run in heading.runs:
        _apply_font(run)

    def _add_fields(fields: list[tuple[str, str]]):
        # 항목 하나당 단락 하나(레이블+플레이스홀더 한 줄). report_file_generator_new.py는
        # label_text 검색으로 채우므로 순서·1:1 대응은 더 이상 필요조건이 아니지만,
        # 스타터 템플릿은 가독성을 위해 이 형태를 유지한다.
        for field, label in fields:
            p = doc.add_paragraph()
            run = p.add_run(f"{label}: ")
            run.bold = True
            run.font.size = Pt(11)
            _apply_font(run)
            _apply_font(p.add_run(_placeholder(field)))

    # 섹션 구분용 제목("참고: 유사 과거 사례" 등)은 넣지 않는다 — 스타터 템플릿을
    # 단순하게 유지하기 위함이며, label_text 검색 매칭 자체는 장식용 단락이 있어도 무방하다.
    _add_fields(REPORT_BODY_FIELDS + RAG_CONTEXT_FIELDS + META_FIELDS)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
