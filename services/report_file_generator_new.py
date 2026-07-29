from __future__ import annotations

import io
import logging
import pathlib
import re
from datetime import datetime

# KB 폰트 경로 (프로젝트 루트의 fonts 디렉토리 기준)
_FONT_DIR = pathlib.Path(__file__).parent.parent / "fonts"
_KBFG_LIGHT = str(_FONT_DIR / "KBFGText-Light.otf")
_KBFG_MEDIUM = str(_FONT_DIR / "KBFGText-Medium.otf")
_KBFG_NAME = "KBFGText"

# PDF 렌더링 색상 (_to_generic_pdf/_text_to_pdf 공유)
_PDF_PURPLE = (94, 74, 155)
_PDF_GRAY = (190, 190, 190)
_PDF_DARK = (50, 50, 50)

logger = logging.getLogger(__name__)


def _system_values() -> dict[str, str]:
    """23개 캐노니컬 필드에 속하지 않는, 생성 시점에 항상 결정되는 시스템 값을 반환한다.

    `{{field}}`(캐노니컬 데이터 계약)와 구분하기 위해 `{{%name%}}` 문법을 쓴다 — 예를 들어
    "보고 일시"는 로그 분석이 수행된 시각(캐노니컬 필드 created_at)이 아니라 "이 보고서
    문서 자체가 지금 생성되는 시점"이라 별도 개념이다. field_usage의 "사용 여부" 판정과
    무관하게 템플릿에 이 플레이스홀더가 있으면 항상 채운다.
    """
    return {"datetime": datetime.now().strftime("%Y-%m-%d %H:%M")}


class ReportFileGeneratorNew:
    """구조화된 항목 값(field_values/table_rows)을 파일(docx/pdf)로 변환하는 서비스 (신규 구현).

    레거시 report_file_generator.py는 AI가 반환한 자유 텍스트 전문을 줄 단위로 peek/consume하며
    원본 양식 단락에 순서대로 대응시켰다 — AI 출력 줄 수가 예상과 다르면 그 지점부터 모든 후속
    단락이 밀려서 채워지는 구조적 결함이 있었다.

    이번 구현은 순서 소비조차 하지 않는다. 캐노니컬 필드 키로부터 결정적으로 만들어지는
    "{{field}}" 플레이스홀더(스타터 템플릿 sample_template_generator.py가 심어두고, 사용자는
    이 마커를 유지한 채 주변 레이블·서식만 자유롭게 커스터마이즈한다는 전제)를 원본 문서에서
    "검색"해 찾아 그 플레이스홀더 부분만 값으로 치환하고 나머지 문단 내용은 그대로 둔다.
    캐노니컬이 아닌 문단(양식 고유 항목)은 애초에 플레이스홀더가 없으므로 자연히 건드리지 않는다.
    """

    def generate(
        self, field_values: list[dict], table_rows: list[list], table_columns: list[str], file_mime: str,
        template_bytes: bytes | None = None, title: str = "", table_column_indices: list[int] | None = None,
        template_text: str | None = None, table_field_keys: list[str] | None = None,
    ) -> tuple[bytes, str]:
        """항목 값을 파일 바이트와 MIME 타입으로 변환한다.

        Args:
            field_values: [{"field","label","label_text","value"}, ...] (표 셀 제외 항목)
            table_rows: 행별 셀 값 리스트 (문서 내 첫 번째 표에 채움, 표 항목이 없으면 빈 리스트)
            table_columns: 표 열 레이블 목록 (원본 서식이 없을 때 헤더로 사용)
            file_mime: 출력 파일 MIME 타입 (docx/pdf)
            template_bytes: 원본 양식 .docx 파일 바이트 (서식 보존용, docx이고 있을 때만 사용)
            title: 원본 양식이 없을 때(txt/md 업로드) 새 문서 상단에 넣을 제목
            table_column_indices: table_rows의 각 열이 실제 표의 몇 번째 물리적 열에 대응하는지
                (used_table_fields()의 table_column_index) — 표에 캐노니컬 필드가 없는 "빈 열"이
                섞여 있어도 값이 엉뚱한 열에 들어가지 않도록 함. None이면 0..N-1 순서로 가정.
            template_text: ReportParser로 평탄화한 원본 템플릿 텍스트 (PDF 전용 — docx는
                template_bytes로 서식을 직접 보존하지만, PDF는 텍스트 치환 후 자체 레이아웃으로
                그린다). 있으면 PDF도 항상 이 템플릿을 사용한다.
            table_field_keys: 표 셀 캐노니컬 필드 키 목록 (물리적 열 순서) — PDF 템플릿 치환 시
                표 플레이스홀더를 찾는 데 사용.
        Returns:
            (파일 바이트, 실제 MIME 타입) 튜플
        """
        is_docx = "wordprocessingml" in (file_mime or "")

        if is_docx and template_bytes:
            return self._fill_docx_template_new(template_bytes, field_values, table_rows, table_column_indices), file_mime
        if is_docx:
            return self._to_generic_docx(field_values, table_rows, table_columns, title), file_mime
        if "pdf" in (file_mime or ""):
            if template_text:
                filled_text = self._fill_text_template_new(template_text, field_values, table_rows, table_field_keys or [])
                logger.info("[report_file_generator_new] (PDF) 치환된 템플릿 텍스트:\n%s", filled_text)
                return self._text_to_pdf(filled_text), "application/pdf"
            return self._to_generic_pdf(field_values, table_rows, table_columns, title), "application/pdf"

        lines = [f"{fv.get('label') or fv.get('field', '')}: {fv.get('value', '')}" for fv in field_values]
        return "\n".join(lines).encode("utf-8"), "text/plain; charset=utf-8"

    # ── 서식 보존 채우기 (원본 .docx 양식이 있는 경우) ─────────────────────────

    def _fill_docx_template_new(
        self, template_bytes: bytes, field_values: list[dict], table_rows: list[list],
        table_column_indices: list[int] | None = None,
    ) -> bytes:
        """원본 .docx 양식의 서식을 유지한 채, {{field}} 플레이스홀더를 값으로 치환한다.

        스타터 템플릿(sample_template_generator.py)은 각 캐노니컬 필드를 "레이블: {{field}}"
        형태로 담고, 사용자는 이 {{field}} 마커를 유지한 채 주변 레이블 텍스트·서식만 자유롭게
        고쳐 실제 조직 양식으로 만든다. 따라서 값을 넣을 위치는 AI가 추출한 label_text(레이블
        원문)가 아니라, 캐노니컬 필드 키로부터 결정적으로 만들어지는 "{{field}}" 문자열을
        문서에서 검색해 찾는 것이 맞다 — AI가 레이블 공백·서식까지 정확히 그대로 복제해야
        하는 부담이 없고, 치환도 그 플레이스홀더 부분만 값으로 바꿔 나머지 문단 내용(실제
        레이블 텍스트 등)은 그대로 보존한다.

        Args:
            template_bytes: 원본 양식 .docx 파일 바이트
            field_values: [{"field","value",...}, ...] — field로 "{{field}}" 플레이스홀더를 검색
            table_rows: 문서 내 첫 번째 표에 채울 행별 셀 값
            table_column_indices: table_rows 각 열이 대응하는 실제 물리적 열 인덱스 (None이면 0..N-1)
        Returns:
            서식 보존된 .docx 파일 바이트
        """
        from docx import Document
        from docx.text.paragraph import Paragraph
        from docx.table import Table

        doc = Document(io.BytesIO(template_bytes))
        paragraphs: list = []
        tables: list = []
        for element in list(doc.element.body):
            tag = element.tag.split("}")[-1] if "}" in element.tag else element.tag
            if tag == "p":
                paragraphs.append(Paragraph(element, doc))
            elif tag == "tbl":
                tables.append(Table(element, doc))

        for fv in field_values:
            field_key = fv.get("field", "")
            if not field_key:
                continue
            placeholder = "{{" + field_key + "}}"
            value = fv.get("value", "")

            # 같은 필드의 플레이스홀더가 문서 안에 여러 번(예: 상단 요약 + 하단 상세 표)
            # 나올 수 있다 — str.format()이 모든 자리를 채우는 것처럼, 첫 문단만 채우고
            # 끝내지 않고 발견되는 모든 문단을 채운다.
            found = False
            for para in paragraphs:
                if placeholder in para.text:
                    self._set_para_text(para, para.text.replace(placeholder, value))
                    found = True

            if not found:
                logger.warning(
                    "[report_file_generator_new] 플레이스홀더 '%s'를 찾지 못함 (field=%s)",
                    placeholder, field_key,
                )

        # 캐노니컬 필드가 아닌 시스템 값("{{%name%}}") — field_usage와 무관하게 항상 시도하고,
        # 없으면 그 템플릿이 이 값을 안 쓴다는 뜻이므로 경고하지 않는다.
        for name, value in _system_values().items():
            placeholder = "{{%" + name + "%}}"
            for para in paragraphs:
                if placeholder in para.text:
                    self._set_para_text(para, para.text.replace(placeholder, value))

        if table_rows and tables:
            self._fill_table(tables[0], table_rows, table_column_indices)

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    def _fill_text_template_new(
        self, template_text: str, field_values: list[dict], table_rows: list[list], table_field_keys: list[str],
    ) -> str:
        """평탄화된 템플릿 텍스트에서 "{{field}}" 플레이스홀더를 값으로 치환한다 (PDF 전용 경로).

        docx 경로(_fill_docx_template_new)와 원칙은 동일하다 — 순서로 추측하지 않고
        플레이스홀더 문자열을 검색해 위치를 찾고, 그 부분만 치환해 나머지 텍스트(레이블,
        캐노니컬이 아닌 문단)는 그대로 보존한다. 다만 PDF는 docx처럼 실제 서식을 그대로
        보존할 수 없으므로(진짜 변환기가 아니라 텍스트 치환 방식), 문서 구조를 텍스트
        한 줄 단위로 다룬다.

        표는 report_parser.py 규칙상 셀을 "|||"로 합친 한 줄로 표현된다. 그 표 템플릿 줄을
        찾아 table_rows 행 수만큼 복제하며 각 줄의 플레이스홀더를 해당 행의 값으로 바꾼다 —
        docx _fill_table()의 행 확장을 텍스트 줄 단위로 구현한 것이다.

        Args:
            template_text: ReportParser로 평탄화한 원본 템플릿 텍스트
            field_values: [{"field","value",...}, ...] — 표 셀이 아닌 항목
            table_rows: 행별 셀 값 리스트
            table_field_keys: 표 셀 캐노니컬 필드 키 목록 (물리적 열 순서, table_rows 열과 대응)
        Returns:
            치환된 텍스트
        """
        lines = template_text.split("\n")

        for fv in field_values:
            field_key = fv.get("field", "")
            if not field_key:
                continue
            placeholder = "{{" + field_key + "}}"
            value = fv.get("value", "")

            logger.info("[report_file_generator_new] (PDF) 플레이스홀더 치환 시도: %s -> %s", placeholder, value)

            # 같은 필드의 플레이스홀더가 템플릿 안에 여러 번(예: 상단 요약 + 하단 상세 표)
            # 나올 수 있다 — str.format()이 모든 자리를 채우는 것처럼, 첫 줄만 채우고 끝내지
            # 않고 발견되는 모든 줄을 채운다.
            found = False
            for i, line in enumerate(lines):
                if placeholder in line:
                    lines[i] = line.replace(placeholder, value)
                    found = True
            if not found:
                logger.warning(
                    "[report_file_generator_new] (PDF) 플레이스홀더 '%s'를 찾지 못함 (field=%s)",
                    placeholder, field_key,
                )

        if table_rows and table_field_keys:
            placeholders = ["{{" + k + "}}" for k in table_field_keys]
            template_row_idx = None
            for i, line in enumerate(lines):
                if any(p in line for p in placeholders):
                    template_row_idx = i
                    break

            if template_row_idx is None:
                logger.warning("[report_file_generator_new] (PDF) 표 플레이스홀더를 찾지 못함: %s", placeholders)
            else:
                template_row_line = lines[template_row_idx]
                new_rows = []
                for row in table_rows:
                    new_line = template_row_line
                    for p, val in zip(placeholders, row):
                        new_line = new_line.replace(p, val)
                    new_rows.append(new_line)
                lines[template_row_idx:template_row_idx + 1] = new_rows

        # 캐노니컬 필드가 아닌 시스템 값("{{%name%}}") — field_usage와 무관하게 항상 시도하고,
        # 없으면 그 템플릿이 이 값을 안 쓴다는 뜻이므로 경고하지 않는다.
        for name, value in _system_values().items():
            placeholder = "{{%" + name + "%}}"
            for i, line in enumerate(lines):
                if placeholder in line:
                    lines[i] = line.replace(placeholder, value)

        return "\n".join(lines)

    def _fill_table(self, table, rows_data: list, column_indices: list[int] | None = None) -> None:
        """표 데이터 행을 채운다. 첫 행은 헤더로 간주해 보존하고, 이후 행부터 채운다.
        제공된 행이 템플릿 행보다 많으면 새 행을 추가하고, 적으면 남는 행을 비운다.

        column_indices로 각 값이 실제 몇 번째 물리적 열에 들어가야 하는지를 안다 — 표에
        캐노니컬 필드가 없는 "빈 열"(예: 일자/시간/발생경과 중 시간처럼 우리 23개 필드
        어디에도 해당 안 되는 열)이 중간에 섞여 있으면, 값을 0번부터 밀어넣는 방식으로는
        엉뚱한 물리적 열에 값이 들어가는 문제가 실측으로 확인됐다. 매핑되지 않은 열은
        원본 내용을 그대로 두고 건드리지 않는다 (문단 플레이스홀더 치환과 동일한 원칙).

        Args:
            table: python-docx Table 객체
            rows_data: 행별 셀 값 리스트
            column_indices: rows_data의 각 열이 대응하는 실제 물리적 열 인덱스 (None이면 0..N-1)
        """
        all_rows = list(table.rows)
        data_rows = all_rows[1:] if len(all_rows) > 1 else all_rows

        for i, row in enumerate(data_rows):
            values = rows_data[i] if i < len(rows_data) else None
            if not values:
                continue
            physical_cells = self._unique_cells(row.cells)
            for k, val in enumerate(values):
                col_idx = column_indices[k] if column_indices and k < len(column_indices) else k
                if 0 <= col_idx < len(physical_cells):
                    self._set_cell_text(physical_cells[col_idx], val)

        for values in rows_data[len(data_rows):]:
            new_row = table.add_row()
            physical_cells = self._unique_cells(new_row.cells)
            for k, val in enumerate(values):
                col_idx = column_indices[k] if column_indices and k < len(column_indices) else k
                if 0 <= col_idx < len(physical_cells):
                    self._set_cell_text(physical_cells[col_idx], val)

    @staticmethod
    def _unique_cells(cells):
        """병합된 셀이 중복 참조되는 것을 제거하고 고유 셀 목록을 반환한다."""
        seen_ids = set()
        unique = []
        for cell in cells:
            cid = id(cell._tc)
            if cid in seen_ids:
                continue
            seen_ids.add(cid)
            unique.append(cell)
        return unique

    @staticmethod
    def _set_para_text(para, text: str) -> None:
        """단락 텍스트를 교체하고 KB 폰트를 적용한다."""
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        if not para.runs:
            run = para.add_run(text)
        else:
            run = para.runs[0]
            run.text = text
            for extra in para.runs[1:]:
                extra.text = ""

        run.font.name = _KBFG_NAME
        rpr = run._r.get_or_add_rPr()
        rFonts = rpr.find(qn('w:rFonts'))
        if rFonts is None:
            rFonts = OxmlElement('w:rFonts')
            rpr.insert(0, rFonts)
        rFonts.set(qn('w:ascii'), _KBFG_NAME)
        rFonts.set(qn('w:hAnsi'), _KBFG_NAME)
        rFonts.set(qn('w:eastAsia'), _KBFG_NAME)

    @classmethod
    def _set_cell_text(cls, cell, text: str) -> None:
        """표 셀 텍스트를 교체한다 (첫 단락에만 텍스트, 나머지 단락은 비움)."""
        for i, para in enumerate(cell.paragraphs):
            cls._set_para_text(para, text if i == 0 else "")

    # ── 원본 양식이 없을 때(txt/md 업로드) 쓰는 최소 렌더러 ─────────────────────

    def _to_generic_docx(self, field_values: list[dict], table_rows: list[list], table_columns: list[str], title: str) -> bytes:
        """원본 서식이 없을 때, 항목 값을 "레이블: 값" 목록 + 표로 그린 .docx를 생성한다.

        Args:
            field_values: [{"label","field","value"}, ...]
            table_rows: 행별 셀 값 리스트
            table_columns: 표 헤더로 쓸 열 레이블 목록
            title: 문서 상단 제목
        Returns:
            .docx 파일 바이트
        """
        from docx import Document
        from docx.shared import Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml.ns import qn

        doc = Document()
        normal = doc.styles["Normal"]
        normal.font.name = _KBFG_NAME
        normal.font.size = Pt(10)
        try:
            normal.element.rPr.rFonts.set(qn('w:eastAsia'), _KBFG_NAME)
        except Exception:
            pass

        if title:
            heading = doc.add_heading(title, level=1)
            heading.alignment = WD_ALIGN_PARAGRAPH.CENTER

        for fv in field_values:
            p = doc.add_paragraph()
            label_run = p.add_run(f"{fv.get('label') or fv.get('field', '')}: ")
            label_run.bold = True
            p.add_run(fv.get("value", ""))

        if table_rows:
            n = len(table_columns) or len(table_rows[0])
            tbl = doc.add_table(rows=1 + len(table_rows), cols=n)
            tbl.style = 'Table Grid'
            for ci, col in enumerate((table_columns + [''] * n)[:n]):
                tbl.cell(0, ci).text = col
            for ri, row in enumerate(table_rows, start=1):
                for ci, val in enumerate((row + [''] * n)[:n]):
                    tbl.cell(ri, ci).text = val
            doc.add_paragraph()

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    @staticmethod
    def _make_pdf():
        """KBFG 폰트·여백이 적용된 FPDF 인스턴스를 생성한다.

        Returns:
            (pdf, 유효 폭) 튜플 — 유효 폭(pdf.epw)은 여백을 제외한 실제 그릴 수 있는 너비
        """
        from fpdf import FPDF

        pdf = FPDF()
        pdf.add_font(_KBFG_NAME, style="", fname=_KBFG_LIGHT)
        pdf.add_font(_KBFG_NAME, style="B", fname=_KBFG_MEDIUM)
        pdf.set_margins(20, 20, 20)
        pdf.set_auto_page_break(auto=True, margin=20)
        pdf.add_page()
        return pdf, pdf.epw

    @staticmethod
    def _pdf_helpers(pdf, w: float):
        """`_to_generic_pdf`/`_text_to_pdf`가 공유하는 렌더링 클로저(sf/hrule/render_value/render_table)를 만든다.

        레거시 report_file_generator.py:_to_pdf()에서 검증된 렌더링 기법(글자 단위 줄바꿈,
        표 셀 자동 높이 계산, 섹션 색상 등)을 이 서비스의 데이터 모델에 맞게 이식한 것이다.
        이전 버전은 wrapmode를 지정하지 않아 한글이 공백 기준으로만 줄바꿈되고(문장 전체가
        줄바꿈 없이 이어질 수 있음), 표는 pdf.cell()로 고정 높이 한 줄만 그려 긴 값이 셀
        밖으로 잘리는 문제가 있었다 — 둘 다 실측으로 확인된 결함이다.

        Returns:
            (sf, hrule, render_value, render_table) 클로저 튜플
        """
        from fpdf import XPos, YPos

        def sf(size=10, bold=False, color=None):
            """폰트·텍스트 색상을 일괄 설정한다."""
            pdf.set_font(_KBFG_NAME, style="B" if bold else "", size=size)
            pdf.set_text_color(*(color or _PDF_DARK))

        def hrule():
            """현재 Y 위치에 얇은 회색 수평선을 그린다."""
            y = pdf.get_y()
            pdf.set_draw_color(*_PDF_GRAY)
            pdf.set_line_width(0.3)
            pdf.line(pdf.l_margin, y, pdf.l_margin + w, y)
            pdf.set_draw_color(0, 0, 0)
            pdf.set_line_width(0.2)

        def render_value(text: str):
            """값 문자열을 줄 단위로 순회하며, 불릿·번호 목록 줄은 기호를 살려 렌더링한다."""
            sf(10, False, _PDF_DARK)
            for line in (text or "").split("\n"):
                stripped = line.strip()
                if re.match(r'^[-*]\s', stripped):
                    pdf.set_x(pdf.l_margin + 4)
                    pdf.multi_cell(w - 4, 6, "• " + stripped[2:].strip(),
                                   new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                elif re.match(r'^\d+[.)]\s', stripped):
                    pdf.set_x(pdf.l_margin + 2)
                    pdf.multi_cell(w - 2, 6, stripped,
                                   new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                else:
                    pdf.set_x(pdf.l_margin)
                    pdf.multi_cell(w, 6, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")

        def render_table(columns: list[str], rows: list[list]):
            """열 헤더 + 행 데이터를, 셀별 예상 줄바꿈 수로 계산한 행 높이와 함께 격자로 렌더링한다."""
            n = len(columns) or (len(rows[0]) if rows else 0)
            if not n:
                return
            col_w = w / n
            line_h = 6.5
            x0 = pdf.l_margin

            for ri, row_cells in enumerate([columns] + rows):
                is_header = (ri == 0)
                sf(9, is_header)
                cells = (list(row_cells) + [''] * n)[:n]

                row_h = line_h
                for txt in cells:
                    avail = max(col_w - 4, 1)
                    sw = pdf.get_string_width(txt or "")
                    n_lines = max(1, int((sw - 1) // avail) + 1)
                    row_h = max(row_h, n_lines * line_h)

                row_y = pdf.get_y()
                x = x0
                for txt in cells:
                    pdf.set_fill_color(235, 235, 242) if is_header else pdf.set_fill_color(255, 255, 255)
                    pdf.rect(x, row_y, col_w, row_h, style='FD')
                    pdf.set_xy(x + 1, row_y + 1)
                    pdf.multi_cell(col_w - 2, line_h, txt or "", border=0, fill=False,
                                   new_x=XPos.LMARGIN, new_y=YPos.TOP, wrapmode="CHAR")
                    x += col_w
                pdf.set_y(row_y + row_h)

        return sf, hrule, render_value, render_table

    def _to_generic_pdf(self, field_values: list[dict], table_rows: list[list], table_columns: list[str], title: str) -> bytes:
        """원본 템플릿 텍스트를 얻지 못한 예외적인 경우의 최종 안전망: 항목 값을
        "레이블: 값" 목록 + 표로만 그린 PDF를 생성한다 (등록된 템플릿은 반영하지 않음).

        정상 경로에서는 generate()가 template_text가 있으면 _fill_text_template_new +
        _text_to_pdf로 실제 템플릿을 반영한다 — 이 메서드는 그게 불가능할 때만 쓰인다.

        Args:
            field_values: [{"label","field","value"}, ...]
            table_rows: 행별 셀 값 리스트
            table_columns: 표 헤더로 쓸 열 레이블 목록
            title: 문서 상단 제목
        Returns:
            .pdf 파일 바이트
        """
        from fpdf import XPos, YPos

        pdf, w = self._make_pdf()
        sf, hrule, render_value, render_table = self._pdf_helpers(pdf, w)

        if title:
            sf(16, True, _PDF_DARK)
            pdf.multi_cell(w, 10, title, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
            pdf.ln(2)
            hrule()
            pdf.ln(4)

        for fv in field_values:
            sf(10.5, True, _PDF_PURPLE)
            pdf.multi_cell(w, 6, fv.get('label') or fv.get('field', ''),
                           new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
            render_value(fv.get("value", ""))
            pdf.ln(1)
            hrule()
            pdf.ln(3)

        if table_rows:
            pdf.ln(2)
            render_table(table_columns, table_rows)
            pdf.ln(4)

        return bytes(pdf.output())

    @staticmethod
    def _clean_html_for_pdf(content: str) -> str:
        """HTML 태그만 제거하고 Markdown 문법은 보존한다 (PDF 렌더러용).

        레거시 report_file_generator.py:_clean_html_for_pdf()를 그대로 이식했다 — 사용자가
        올리는 템플릿(txt/md)이 순수 "레이블: {{field}}" 줄이 아니라 실제 HTML 마크업
        (`<div>`/`<h1>`/`<code>`/`&nbsp;` 등)을 섞어 쓰는 경우, 이 전처리 없이는 태그와
        엔티티가 그대로 텍스트로 렌더링되어 깨져 보인다.

        Args:
            content: 원본 텍스트 (HTML/Markdown 혼합 가능)
        Returns:
            HTML 태그 제거 후 텍스트
        """
        import html as _html

        text = content.strip()
        text = re.sub(r'^```[a-zA-Z]*\n?', '', text, flags=re.MULTILINE)
        text = re.sub(r'\n?```$', '', text, flags=re.MULTILINE)
        text = re.sub(r'<br\s*/?>', '\n', text, flags=re.IGNORECASE)
        text = re.sub(r'<[^>]+>', '', text)
        text = _html.unescape(text)
        text = text.replace('\xa0', ' ')
        text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
        text = re.sub(r'__(.+?)__', r'\1', text)

        def _py_list(m):
            items = re.findall(r"['\"](.+?)['\"](?:,|$|\s*\])", m.group(0))
            return '\n'.join(f"- {it}" for it in items) if items else m.group(0)

        text = re.sub(r"\[(?:\s*['\"].+?['\"]\s*,?\s*)+\]", _py_list, text, flags=re.DOTALL)
        return text

    def _text_to_pdf(self, text: str) -> bytes:
        """{{field}} 치환이 끝난 템플릿 텍스트를 KB 스타일 PDF로 그린다.

        레거시 services/report_file_generator.py:_to_pdf()를 그대로 이식했다 — 마크다운
        (H1~H3, 수평 구분선, 인용 블록, 진짜 `|...|` 마크다운 표, 불릿/번호 목록, CONFIDENTIAL
        배너, 메타 정보 줄 등)과 DEFAULT_TEMPLATE([섹션명] 형식) 모두 처리하는, 이미 검증된
        렌더러다. 사용자가 올리는 실제 템플릿이 "레이블: {{field}}" 한 줄짜리 단순 구조를
        넘어 이런 풍부한 마크다운/HTML 혼합 문서일 수 있어(실측으로 확인됨), 자체 축소판
        대신 레거시 로직을 그대로 재사용한다.

        report_parser.py가 docx 표를 "|||"로 셀을 합친 한 줄로 평탄화하는 우리 고유 규칙은
        레거시에 없던 개념이므로, 그 판별만 추가로 얹었다(진짜 마크다운 표는 `|`로 줄이
        시작하지만 "|||" 평탄화 줄은 그렇지 않아 서로 겹치지 않는다).

        Args:
            text: _fill_text_template_new()로 치환된 템플릿 텍스트
        Returns:
            .pdf 파일 바이트
        """
        from fpdf import FPDF, XPos, YPos

        content = text or ""
        is_md = bool(re.search(r'^#{1,3}\s', content, re.MULTILINE))
        content = self._clean_html_for_pdf(content)

        pdf = FPDF()
        pdf.add_font(_KBFG_NAME, style="", fname=_KBFG_LIGHT)
        pdf.add_font(_KBFG_NAME, style="B", fname=_KBFG_MEDIUM)
        pdf.set_margins(22, 28, 22)
        pdf.set_auto_page_break(auto=True, margin=22)
        pdf.add_page()

        w = pdf.epw
        PURPLE = (94, 74, 155)
        GRAY = (120, 120, 120)
        DARK = (50, 50, 50)

        def sf(size=9.5, bold=False, color=None):
            """폰트 및 텍스트 색상 일괄 설정"""
            pdf.set_font(_KBFG_NAME, style="B" if bold else "", size=size)
            pdf.set_text_color(*(color or DARK))

        def hrule(color=(190, 190, 190), lw=0.3):
            """현재 Y 위치에 수평선을 그린다."""
            y = pdf.get_y()
            pdf.set_draw_color(*color)
            pdf.set_line_width(lw)
            pdf.line(22, y, 22 + w, y)
            pdf.set_draw_color(0, 0, 0)
            pdf.set_line_width(0.2)

        def section_header(text):
            """퍼플 섹션 헤더 + 하단 라인을 렌더링한다."""
            pdf.ln(4)
            sf(11.5, True, PURPLE)
            pdf.multi_cell(w, 7, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
            pdf.set_draw_color(*PURPLE)
            pdf.set_line_width(0.4)
            pdf.line(22, pdf.get_y(), 22 + w, pdf.get_y())
            pdf.set_draw_color(0, 0, 0)
            pdf.set_line_width(0.2)
            pdf.ln(3)

        def render_table(rows):
            """마크다운 테이블을 셀 격자로 렌더링한다. 긴 텍스트는 자동 줄바꿈한다."""
            if not rows:
                return
            n = max(len(r) for r in rows)
            col_w = ([w * 0.33, w * 0.67] if n == 2 else [w / n] * n)
            line_h = 6.5
            x0 = pdf.l_margin

            for ri, row in enumerate(rows):
                is_h = (ri == 0)
                sf(9, is_h)
                cells = (row + [''] * n)[:n]

                row_h = line_h
                for ci, txt in enumerate(cells):
                    cw = col_w[ci] if ci < len(col_w) else w / n
                    avail = max(cw - 4, 1)
                    sw = pdf.get_string_width(txt) if txt else 0
                    n_lines = max(1, int((sw - 1) // avail) + 1)
                    row_h = max(row_h, n_lines * line_h)

                row_y = pdf.get_y()
                x = x0
                for ci, txt in enumerate(cells):
                    cw = col_w[ci] if ci < len(col_w) else w / n
                    pdf.set_fill_color(235, 235, 242) if is_h else pdf.set_fill_color(255, 255, 255)
                    pdf.rect(x, row_y, cw, row_h, style='FD')
                    pdf.set_xy(x + 1, row_y + 1)
                    pdf.multi_cell(cw - 2, line_h, txt, border=0, fill=False,
                                   new_x=XPos.LMARGIN, new_y=YPos.TOP)
                    x += cw
                pdf.set_y(row_y + row_h)
            pdf.ln(2)

        lines = content.split('\n')

        # 헤더 블록 사전 식별: CONFIDENTIAL 이후 제목/부제목 줄 판별
        # (# 마커 없이 평문으로 쓴 경우를 커버한다)
        header_roles: dict[int, str] = {}
        _cf_found = False
        _title_found = False
        for _idx, _l in enumerate(lines):
            _s = _l.strip()
            if not _s:
                continue
            if not _cf_found:
                if 'CONFIDENTIAL' in _s and '대외비' in _s:
                    _cf_found = True
                continue
            if '｜' in _s or re.match(r'^[-=]{3,}$', _s):
                break
            if re.match(r'^#{1,2}\s+[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]', _s):
                break
            if re.match(r'^#{1,3}\s', _s):
                if not _title_found and re.match(r'^# (?!#)', _s):
                    _title_found = True
                elif _title_found:
                    break
                continue
            if not _title_found:
                header_roles[_idx] = 'title'
                _title_found = True
            else:
                header_roles[_idx] = 'subtitle'
                break

        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()

            if not stripped:
                pdf.ln(3)
                i += 1
                continue

            if 'CONFIDENTIAL' in stripped and '대외비' in stripped:
                sf(7.5, False, (160, 160, 160))
                pdf.cell(w, 5, stripped, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(1)
                i += 1
                continue

            if i in header_roles:
                role = header_roles[i]
                if role == 'title':
                    pdf.ln(2)
                    sf(20, True, DARK)
                    pdf.multi_cell(w, 11, stripped, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                    pdf.ln(2)
                else:
                    pdf.ln(1)
                    sf(13, True, DARK)
                    pdf.multi_cell(w, 8, stripped, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                    pdf.ln(3)
                i += 1
                continue

            if is_md and re.match(r'^# (?!#)', stripped):
                text_ = stripped[2:].strip()
                sf(20, True, DARK)
                pdf.multi_cell(w, 11, text_, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(2)
                i += 1
                continue

            if is_md and re.match(r'^## (?!#)', stripped):
                text_ = stripped[3:].strip()
                if re.match(r'^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]', text_):
                    section_header(text_)
                else:
                    pdf.ln(1)
                    sf(13, True, DARK)
                    pdf.multi_cell(w, 8, text_, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                    pdf.ln(2)
                i += 1
                continue

            if is_md and re.match(r'^### ', stripped):
                text_ = stripped[4:].strip()
                pdf.ln(3)
                sf(10, True, DARK)
                pdf.multi_cell(w, 6, text_, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(1)
                i += 1
                continue

            if re.match(r'^[-=]{3,}$', stripped):
                pdf.ln(2)
                hrule((180, 180, 180), 0.5)
                pdf.ln(5)
                i += 1
                continue

            # report_parser.py 고유 규칙: docx 표를 "|||"로 셀을 합친 한 줄로 평탄화한 것.
            # 진짜 마크다운 표(아래 분기, "|"로 줄이 시작)와는 서로 겹치지 않는다.
            if "|||" in stripped and not stripped.startswith('|'):
                tbl_rows = []
                while i < len(lines) and "|||" in lines[i].strip() and not lines[i].strip().startswith('|'):
                    tbl_rows.append([c.strip() for c in lines[i].strip().split("|||")])
                    i += 1
                pdf.ln(1)
                render_table(tbl_rows)
                continue

            if stripped.startswith('|'):
                tbl_rows = []
                while i < len(lines) and lines[i].strip().startswith('|'):
                    rs = lines[i].strip()
                    if not re.match(r'^[\s|:\-]+$', rs):
                        tbl_rows.append([c.strip() for c in rs.strip('|').split('|')])
                    i += 1
                pdf.ln(1)
                render_table(tbl_rows)
                continue

            if stripped.startswith('> '):
                bq = []
                while i < len(lines) and lines[i].strip().startswith('> '):
                    bq.append(lines[i].strip()[2:])
                    i += 1
                y0 = pdf.get_y()
                pdf.set_x(22 + 5)
                sf(9.5, False, (80, 80, 80))
                pdf.multi_cell(w - 5, 6, '\n'.join(bq), new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                y1 = pdf.get_y()
                pdf.set_draw_color(*PURPLE)
                pdf.set_line_width(1.2)
                pdf.line(22, y0, 22, y1)
                pdf.set_draw_color(0, 0, 0)
                pdf.set_line_width(0.2)
                pdf.ln(2)
                continue

            if re.match(r'^[-*]\s', stripped):
                sf(9.5, False, DARK)
                pdf.set_x(22 + 5)
                pdf.multi_cell(w - 5, 6, '• ' + stripped[2:].strip(),
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            if re.match(r'^\s*\d+[.)]\s', stripped):
                sf(9.5, False, DARK)
                pdf.set_x(22 + 3)
                pdf.multi_cell(w - 3, 6, stripped, new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            _inner = stripped[1:-1] if len(stripped) >= 2 else ''
            if (stripped.startswith('[') and stripped.endswith(']')
                    and not re.match(r'^\[https?:', stripped)
                    and '[' not in _inner
                    and len(stripped) <= 20):
                section_header(stripped)
                i += 1
                continue

            # (레거시의 "메타 정보 줄" 키워드 부분 문자열 판별 분기는 여기서 제거했다 —
            # '분석 일시'/'로그 파일'/'분석 AI'/'심각도'/'보고 일시' 키워드가 레거시
            # DEFAULT_TEMPLATE의 한 줄짜리 고정 헤더를 감지하려던 것이었는데, 캐노니컬
            # 필드 레이블("유사 사례 심각도:", "로그 파일명:" 등)이 이 키워드를 부분
            # 문자열로 우연히 포함해 일반 본문 줄까지 중앙 정렬 회색으로 오탐되는 버그가
            # 실측으로 확인됐다. 우리 시스템의 실제 메타 줄은 "｜"로 구분되어 있어 바로
            # 아래 분기가 이미 정확하게 처리한다.)
            if '｜' in stripped:
                sf(8.5, False, GRAY)
                pdf.multi_cell(w, 5, stripped, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            if re.match(r'^\*.+\*$', stripped):
                sf(8.5, False, GRAY)
                pdf.multi_cell(w, 5, stripped.strip('*'), align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            if stripped == '장애 분석 보고서' and not is_md:
                sf(7.5, False, (160, 160, 160))
                pdf.cell(w, 5, 'CONFIDENTIAL  ·  대외비', align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(1)
                sf(20, True, DARK)
                pdf.multi_cell(w, 11, '전산 장애 발생 보고', align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(3)
                i += 1
                continue

            if any(kw in stripped for kw in ('본 보고서는', '내용의 정확성은', '무단 배포', '보고 책임')):
                sf(8.5, False, GRAY)
                pdf.multi_cell(w, 5, stripped, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            sf(9.5, False, DARK)
            pdf.multi_cell(w, 6, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
            i += 1

        return bytes(pdf.output())
