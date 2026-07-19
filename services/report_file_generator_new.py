from __future__ import annotations

import io
import logging
import pathlib

# KB 폰트 경로 (프로젝트 루트의 fonts 디렉토리 기준)
_FONT_DIR = pathlib.Path(__file__).parent.parent / "fonts"
_KBFG_LIGHT = str(_FONT_DIR / "KBFGText-Light.otf")
_KBFG_MEDIUM = str(_FONT_DIR / "KBFGText-Medium.otf")
_KBFG_NAME = "KBFGText"

logger = logging.getLogger(__name__)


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
        Returns:
            (파일 바이트, 실제 MIME 타입) 튜플
        """
        is_docx = "wordprocessingml" in (file_mime or "")

        if is_docx and template_bytes:
            return self._fill_docx_template_new(template_bytes, field_values, table_rows, table_column_indices), file_mime
        if is_docx:
            return self._to_generic_docx(field_values, table_rows, table_columns, title), file_mime
        if "pdf" in (file_mime or ""):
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

        used_paragraph_ids = set()
        for fv in field_values:
            field_key = fv.get("field", "")
            if not field_key:
                continue
            placeholder = "{{" + field_key + "}}"

            target = None
            for para in paragraphs:
                if id(para._p) in used_paragraph_ids:
                    continue
                if placeholder in para.text:
                    target = para
                    break

            if target is None:
                logger.warning(
                    "[report_file_generator_new] 플레이스홀더 '%s'를 찾지 못함 (field=%s)",
                    placeholder, field_key,
                )
                continue

            used_paragraph_ids.add(id(target._p))
            value = fv.get("value", "")
            new_text = target.text.replace(placeholder, value)
            self._set_para_text(target, new_text)

        if table_rows and tables:
            self._fill_table(tables[0], table_rows, table_column_indices)

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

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

    def _to_generic_pdf(self, field_values: list[dict], table_rows: list[list], table_columns: list[str], title: str) -> bytes:
        """원본 서식이 없을 때, 항목 값을 "레이블: 값" 목록 + 표로 그린 PDF를 생성한다.

        Args:
            field_values: [{"label","field","value"}, ...]
            table_rows: 행별 셀 값 리스트
            table_columns: 표 헤더로 쓸 열 레이블 목록
            title: 문서 상단 제목
        Returns:
            .pdf 파일 바이트
        """
        from fpdf import FPDF, XPos, YPos

        pdf = FPDF()
        pdf.add_font(_KBFG_NAME, style="", fname=_KBFG_LIGHT)
        pdf.add_font(_KBFG_NAME, style="B", fname=_KBFG_MEDIUM)
        pdf.set_margins(20, 20, 20)
        pdf.set_auto_page_break(auto=True, margin=20)
        pdf.add_page()
        w = pdf.epw

        if title:
            pdf.set_font(_KBFG_NAME, style="B", size=16)
            pdf.multi_cell(w, 10, title, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(4)

        for fv in field_values:
            pdf.set_font(_KBFG_NAME, style="B", size=10)
            pdf.multi_cell(w, 6, f"{fv.get('label') or fv.get('field', '')}:", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font(_KBFG_NAME, style="", size=10)
            pdf.multi_cell(w, 6, fv.get("value", ""), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(2)

        if table_rows:
            n = len(table_columns) or len(table_rows[0])
            col_w = w / n if n else w

            pdf.set_font(_KBFG_NAME, style="B", size=9)
            for col in (table_columns + [''] * n)[:n]:
                pdf.cell(col_w, 7, col, border=1)
            pdf.ln()

            pdf.set_font(_KBFG_NAME, style="", size=9)
            for row in table_rows:
                for val in (row + [''] * n)[:n]:
                    pdf.cell(col_w, 7, val, border=1)
                pdf.ln()
            pdf.ln(4)

        return bytes(pdf.output())
