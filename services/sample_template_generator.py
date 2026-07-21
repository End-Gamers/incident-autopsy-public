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

_TITLE = "전산 장애 발생 보고"
_GRAY_RGB = (140, 140, 140)


def _placeholder(field: str) -> str:
    """필드명을 {{field}} 플레이스홀더 문자열로 변환한다.

    Args:
        field: 필드명 (예: title, rag_context.title)
    Returns:
        "{{field}}" 형태의 문자열
    """
    return "{{" + field + "}}"


def _system_placeholder(name: str) -> str:
    """캐노니컬 필드가 아닌 시스템 값 이름을 "{{%name%}}" 플레이스홀더 문자열로 변환한다.

    "{{field}}"(23개 데이터 계약 필드)와 구분되는 문법이다 — 예를 들어 "보고 일시"는
    로그 분석이 수행된 시각(캐노니컬 필드 created_at)이 아니라 이 보고서 문서 자체가
    지금 생성되는 시점이라 별도 개념이다 (report_file_generator_new.py:_system_values 참고).

    Args:
        name: 시스템 값 이름 (예: datetime)
    Returns:
        "{{%name%}}" 형태의 문자열
    """
    return "{{%" + name + "%}}"


def _meta_line() -> str:
    """"보고 일시 | 심각도 | 분석 시스템" 헤더 메타 줄을 만든다."""
    return (
        f"보고 일시 {_system_placeholder('datetime')} ｜ "
        f"심각도 {_placeholder('severity')} ｜ "
        f"분석 시스템 {_placeholder('ai_provider')}"
    )


# 헤더/푸터는 report_file_generator_new.py:_text_to_pdf()가 이미 인식하는 패턴(CONFIDENTIAL
# 배너 → 제목/부제 → "｜" 메타 줄(중앙 정렬 회색) → "---"(수평선) → 본문 → "---" → 면책 문구)
# 그대로 구성한다 — 렌더링 코드 변경 없이 PDF에서 바로 KB 스타일로 그려진다.
_HEADER_LINES = [
    "CONFIDENTIAL · 대외비",
    "",
    _TITLE,
    "",
    _placeholder("title"),
    "",
    _meta_line(),
    "",
    "---",
    "",
]

_FOOTER_LINES = [
    "",
    "---",
    "",
    "보고 책임 정보기술부문 ｜ 배포 제한 금융감독원 · 경영진 · IT부문장",
    "본 보고서는 APM 로그를 AI가 자동 분석하여 생성한 초안입니다.",
    "내용의 정확성은 담당 부서가 검토·확인하여야 하며, 무단 배포를 금합니다.",
]


def generate_sample_template_md() -> str:
    """analysis_result·rag_context·메타 정보 전체 필드를 담은 마크다운 스타터 템플릿을 생성한다.
    CONFIDENTIAL 배너·제목·메타 정보 헤더와 보고 책임·면책 문구 푸터로 감싼다.

    Returns:
        마크다운 텍스트
    """
    # report_file_generator_new.py는 {{field}} 플레이스홀더를 검색해 채우므로 장식용 헤더/
    # 푸터가 섞여도 밀리지 않는다. 본문은 단순함을 위해 순수 "레이블: 값" 목록만 유지한다.
    lines = list(_HEADER_LINES)

    for field, label in REPORT_BODY_FIELDS + RAG_CONTEXT_FIELDS + META_FIELDS:
        lines.append(f"{label}: {_placeholder(field)}")
        lines.append("")

    lines.extend(_FOOTER_LINES)
    return "\n".join(lines).rstrip() + "\n"


def generate_sample_template_docx() -> bytes:
    """analysis_result·rag_context·메타 정보 전체 필드를 담은 docx 스타터 템플릿을 생성한다.
    실제 보고서와 동일한 KBFGText 폰트를 적용해 시각적 일관성을 유지하고, CONFIDENTIAL
    배너·제목·메타 정보 헤더와 보고 책임·면책 문구 푸터로 감싼다.

    Returns:
        docx 파일 바이트
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import RGBColor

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

    def _centered(text: str, size: float, bold: bool = False, gray: bool = False):
        """가운데 정렬된 문단을 추가한다 (헤더/푸터용)."""
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        if gray:
            run.font.color.rgb = RGBColor(*_GRAY_RGB)
        _apply_font(run)
        return p

    def _hr():
        """얇은 회색 하단 테두리로 수평 구분선을 그린다."""
        p = doc.add_paragraph()
        p_pr = p._p.get_or_add_pPr()
        borders = OxmlElement('w:pBdr')
        bottom = OxmlElement('w:bottom')
        bottom.set(qn('w:val'), 'single')
        bottom.set(qn('w:sz'), '6')
        bottom.set(qn('w:space'), '1')
        bottom.set(qn('w:color'), 'BEBEBE')
        borders.append(bottom)
        p_pr.append(borders)

    def _add_fields(fields: list[tuple[str, str]]):
        # 항목 하나당 단락 하나(레이블+플레이스홀더 한 줄). report_file_generator_new.py는
        # {{field}} 검색으로 채우므로 순서·1:1 대응은 필요조건이 아니지만, 스타터 템플릿은
        # 가독성을 위해 이 형태를 유지한다.
        for field, label in fields:
            p = doc.add_paragraph()
            run = p.add_run(f"{label}: ")
            run.bold = True
            run.font.size = Pt(11)
            _apply_font(run)
            _apply_font(p.add_run(_placeholder(field)))

    _centered("CONFIDENTIAL · 대외비", 8, gray=True)
    _centered(_TITLE, 20, bold=True)
    _centered(_placeholder("title"), 13, bold=True)
    _centered(_meta_line(), 8.5, gray=True)
    _hr()

    _add_fields(REPORT_BODY_FIELDS + RAG_CONTEXT_FIELDS + META_FIELDS)

    _hr()
    _centered("보고 책임 정보기술부문 ｜ 배포 제한 금융감독원 · 경영진 · IT부문장", 8.5, gray=True)
    _centered("본 보고서는 APM 로그를 AI가 자동 분석하여 생성한 초안입니다.", 8.5, gray=True)
    _centered("내용의 정확성은 담당 부서가 검토·확인하여야 하며, 무단 배포를 금합니다.", 8.5, gray=True)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
