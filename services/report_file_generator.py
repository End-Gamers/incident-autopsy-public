from __future__ import annotations

import io


class ReportFileGenerator:
    """완성 보고서 텍스트를 지정된 파일 형식(bytes)으로 변환하는 서비스.
    template_bytes가 제공되면 원본 서식(정렬·폰트·볼드 등)을 보존하여 채운다."""

    def generate(
        self, content: str, file_mime: str, template_bytes: bytes | None = None
    ) -> tuple[bytes, str]:
        """보고서 텍스트를 파일 바이트와 MIME 타입으로 변환한다.

        Args:
            content: AI가 채운 완성 보고서 텍스트
            file_mime: 출력 파일 MIME 타입 (docx/xlsx/txt)
            template_bytes: 원본 양식 파일 바이트 (서식 보존용, 선택)
        Returns:
            (파일 바이트, 실제 MIME 타입) 튜플
        """
        if "wordprocessingml" in file_mime:
            if template_bytes:
                return self._fill_docx_template(template_bytes, content), file_mime
            return self._to_docx(content), file_mime
        elif "spreadsheetml" in file_mime:
            if template_bytes:
                return self._fill_xlsx_template(template_bytes, content), file_mime
            return self._to_xlsx(content), file_mime
        else:
            return content.encode("utf-8"), "text/plain; charset=utf-8"

    # ── 서식 보존 채우기 ──────────────────────────────────────

    def _fill_docx_template(self, template_bytes: bytes, content: str) -> bytes:
        """원본 .docx 템플릿의 단락 서식을 유지하면서 텍스트를 교체한다.
        표(tbl)는 삭제하고 채워진 내용을 "레이블: 값" 형식의 일반 단락으로 변환한다.

        Args:
            template_bytes: 원본 양식 .docx 파일 바이트
            content: AI가 채운 완성 보고서 텍스트
        Returns:
            서식 보존된 .docx 파일 바이트
        """
        from docx import Document
        from docx.text.paragraph import Paragraph
        from docx.table import Table

        doc = Document(io.BytesIO(template_bytes))
        filled_lines = iter(content.split("\n"))
        body = doc.element.body

        for element in list(body):
            tag = element.tag.split("}")[-1] if "}" in element.tag else element.tag
            if tag == "p":
                para = Paragraph(element, doc)
                line = next(filled_lines, None)
                if line is not None:
                    self._replace_para_text(para, line)
            elif tag == "tbl":
                table = Table(element, doc)
                seen = set()
                row_texts = []  # 각 행을 "레이블: 값" 형식으로 변환한 결과

                for row in table.rows:
                    unique_cells = []
                    for cell in row.cells:
                        cid = id(cell._tc)
                        if cid in seen:
                            continue
                        seen.add(cid)
                        unique_cells.append(cell)

                    # 각 셀의 filled_lines 소비 및 텍스트 수집
                    cell_texts = []
                    for cell in unique_cells:
                        parts = []
                        for _ in cell.paragraphs:
                            line = next(filled_lines, None)
                            if line is not None:
                                parts.append(line)
                        cell_texts.append(" ".join(p for p in parts if p.strip()))

                    non_empty = [t for t in cell_texts if t.strip()]
                    if not non_empty:
                        continue
                    if len(non_empty) == 1:
                        row_texts.append(non_empty[0])
                    else:
                        # 첫 번째 셀(레이블): 값 형식으로 결합
                        row_texts.append(f"{non_empty[0]}: {' '.join(non_empty[1:])}")

                # 표를 삭제하고 일반 단락으로 교체
                idx = list(body).index(element)
                body.remove(element)
                for i, text in enumerate(row_texts):
                    body.insert(idx + i, self._make_plain_para(text))

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    @staticmethod
    def _make_plain_para(text: str):
        """일반 단락 XML 요소를 생성한다.

        Args:
            text: 단락에 넣을 텍스트
        Returns:
            w:p OxmlElement
        """
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        p = OxmlElement('w:p')
        if text:
            r = OxmlElement('w:r')
            t = OxmlElement('w:t')
            if text != text.strip():
                t.set(qn('xml:space'), 'preserve')
            t.text = text
            r.append(t)
            p.append(r)
        return p

    def _fill_xlsx_template(self, template_bytes: bytes, content: str) -> bytes:
        """원본 .xlsx 템플릿의 셀 서식을 유지하면서 값만 교체한다.
        파서(ReportParser)가 iter_rows 순서로 추출했으므로 동일 순서로 교체한다.

        Args:
            template_bytes: 원본 양식 .xlsx 파일 바이트
            content: AI가 채운 완성 보고서 텍스트
        Returns:
            서식 보존된 .xlsx 파일 바이트
        """
        import openpyxl
        from copy import copy

        wb = openpyxl.load_workbook(io.BytesIO(template_bytes))
        filled_lines = iter(content.split("\n"))

        for sheet in wb.worksheets:
            for row in sheet.iter_rows():
                line = next(filled_lines, None)
                if line is None:
                    break
                cols = line.split("\t")
                for j, cell in enumerate(row):
                    cell.value = cols[j] if j < len(cols) else ""

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    @staticmethod
    def _replace_para_text(para, new_text: str) -> None:
        """단락 텍스트를 교체한다.
        - 폰트 크기: 직접 지정을 제거하고 단락 스타일에서 상속 (크기 통일)
        - 볼드: 원본 텍스트와 달라진 경우(새로 채운 내용)에만 제거. 레이블·헤더처럼 텍스트가 그대로인 경우 원본 볼드 유지

        Args:
            para: python-docx Paragraph 객체
            new_text: 교체할 텍스트
        """
        original_text = para.text
        is_new_content = new_text.strip() and new_text != original_text

        if not para.runs:
            if new_text:
                run = para.add_run(new_text)
                run.font.size = None
                if is_new_content:
                    run.font.bold = False
            return

        r0 = para.runs[0]
        r0.text = new_text
        r0.font.size = None  # 직접 지정 크기 제거 → 단락 스타일 상속
        if is_new_content:
            r0.font.bold = False  # 새로 채운 내용은 볼드 제거
        for run in para.runs[1:]:
            run.text = ""

    # ── 서식 없이 새 문서 생성 (폴백) ────────────────────────

    def _to_docx(self, content: str) -> bytes:
        """텍스트를 새 .docx 파일 바이트로 변환한다 (템플릿 없을 때 폴백).

        Args:
            content: 보고서 전문 텍스트
        Returns:
            .docx 파일 바이트
        """
        from docx import Document
        from docx.shared import Pt, RGBColor

        doc = Document()
        style = doc.styles["Normal"]
        style.font.name = "맑은 고딕"
        style.font.size = Pt(10)

        for line in content.split("\n"):
            stripped = line.strip()
            if set(stripped) <= set("═─=─"):
                p = doc.add_paragraph("─" * 40)
                p.runs[0].font.color.rgb = RGBColor(0xAA, 0xAA, 0xAA)
            elif stripped.startswith("[") and stripped.endswith("]"):
                p = doc.add_paragraph(stripped)
                run = p.runs[0]
                run.bold = True
                run.font.size = Pt(10)
            elif stripped:
                doc.add_paragraph(line)
            else:
                doc.add_paragraph()

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    def _to_xlsx(self, content: str) -> bytes:
        """텍스트를 새 .xlsx 파일 바이트로 변환한다 (템플릿 없을 때 폴백).

        Args:
            content: 보고서 전문 텍스트
        Returns:
            .xlsx 파일 바이트
        """
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill

        wb = Workbook()
        ws = wb.active
        ws.title = "장애분석보고서"

        header_fill = PatternFill("solid", fgColor="1A1F30")
        header_font = Font(name="맑은 고딕", size=10, bold=True, color="4F8EF7")
        normal_font = Font(name="맑은 고딕", size=10)
        wrap = Alignment(wrap_text=True, vertical="top")

        for i, line in enumerate(content.split("\n"), start=1):
            cell = ws.cell(row=i, column=1, value=line)
            cell.alignment = wrap
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                cell.font = header_font
                cell.fill = header_fill
            else:
                cell.font = normal_font

        ws.column_dimensions["A"].width = 100
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
