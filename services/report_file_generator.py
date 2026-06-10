from __future__ import annotations

import io
import re

# 표 행에서 날짜·시간 포맷 플레이스홀더 패턴 (AI가 재생성하는 원본 포맷 문자열)
_CELL_PLACEHOLDER_RE = re.compile(r"'YY\.MM\.DD\.|hh:mm\.")


class ReportFileGenerator:
    """완성 보고서 텍스트를 지정된 파일 형식(bytes)으로 변환하는 서비스.
    template_bytes가 제공되면 원본 서식(정렬·폰트·볼드 등)을 보존하여 채운다."""

    def generate(
        self, content: str, file_mime: str, template_bytes: bytes | None = None
    ) -> tuple[bytes, str]:
        """보고서 텍스트를 파일 바이트와 MIME 타입으로 변환한다.

        Args:
            content: AI가 채운 완성 보고서 텍스트
            file_mime: 출력 파일 MIME 타입 (docx/txt)
            template_bytes: 원본 양식 파일 바이트 (서식 보존용, 선택)
        Returns:
            (파일 바이트, 실제 MIME 타입) 튜플
        """
        if "wordprocessingml" in file_mime:
            if template_bytes:
                return self._fill_docx_template(template_bytes, content), file_mime
            return self._to_docx(content), file_mime
        else:
            return content.encode("utf-8"), "text/plain; charset=utf-8"

    # ── 서식 보존 채우기 ──────────────────────────────────────

    def _fill_docx_template(self, template_bytes: bytes, content: str) -> bytes:
        """원본 .docx 템플릿의 단락 서식을 유지하면서 텍스트를 교체한다.
        멀티컬럼 표에서 데이터 행이 템플릿 행보다 많으면 행을 자동으로 추가한다.

        Args:
            template_bytes: 원본 양식 .docx 파일 바이트
            content: AI가 채운 완성 보고서 텍스트
        Returns:
            서식 보존된 .docx 파일 바이트
        """
        import copy
        from docx import Document
        from docx.text.paragraph import Paragraph
        from docx.table import Table

        doc = Document(io.BytesIO(template_bytes))
        # peek-ahead를 위해 리스트+인덱스 방식 사용
        lines = content.split("\n")
        pos = 0

        def _next():
            nonlocal pos
            val = lines[pos] if pos < len(lines) else None
            pos += 1
            return val

        def _peek():
            return lines[pos] if pos < len(lines) else None

        def _is_real_data_line(line):
            """||| 포함이고 플레이스홀더가 없는 실제 데이터 행인지 확인한다."""
            return line is not None and "|||" in line and not _CELL_PLACEHOLDER_RE.search(line)

        def _is_bullet_line(text: str) -> bool:
            """'- '로 시작하는 불릿 항목 줄인지 확인한다."""
            s = text.lstrip()
            return s.startswith("- ") or s == "-"

        def _is_separator_line(text: str) -> bool:
            """━─= 등 구분 문자로만 이루어진 구분선 줄인지 확인한다."""
            s = text.strip()
            return len(s) > 5 and all(c in "━─=─" for c in s)

        def _fill_row_cells(row_cells, line, seen):
            """셀 목록과 ||| 구분 행으로 셀 텍스트를 채운다."""
            cell_values = line.split("|||") if "|||" in line else [line]
            unique = []
            for cell in row_cells:
                cid = id(cell._tc)
                if cid in seen:
                    continue
                seen.add(cid)
                unique.append(cell)
            for i, cell in enumerate(unique):
                value = cell_values[i] if i < len(cell_values) else ""
                for j, para in enumerate(cell.paragraphs):
                    self._replace_para_text(para, value if j == 0 else "")

        body = doc.element.body
        # 가장 최근 처리된 '- ' 불릿 단락 요소 (슬롯 부족 시 복제용)
        prev_bullet_elem = None

        for element in list(body):
            tag = element.tag.split("}")[-1] if "}" in element.tag else element.tag
            if tag == "p":
                para = Paragraph(element, doc)
                tmpl_text = para.text
                is_tmpl_bullet = _is_bullet_line(tmpl_text)
                line = _next()

                # 템플릿 단락이 불릿이 아닌데 AI 줄이 불릿이면:
                # 이전 불릿 단락을 복제하여 오버플로우 항목을 삽입한다
                if not is_tmpl_bullet and prev_bullet_elem is not None:
                    while line is not None and _is_bullet_line(line):
                        new_elem = copy.deepcopy(prev_bullet_elem)
                        element.addprevious(new_elem)
                        self._replace_para_text(Paragraph(new_elem, doc), line)
                        line = _next()

                # 템플릿 단락에 내용이 있는데 AI 줄이 비어 있으면:
                # AI가 섹션 사이에 삽입한 빈 줄을 건너뛰고 실제 내용 줄을 찾는다
                if line is not None and line.strip() == '' and tmpl_text.strip() != '':
                    while line is not None and line.strip() == '':
                        line = _next()

                # 템플릿이 구분선이 아닌데 AI 줄이 구분선이면 건너뜀
                # (AI가 양식에 없는 섹션 구분선을 추가 삽입하는 경우)
                if (
                    line is not None
                    and _is_separator_line(line)
                    and not _is_separator_line(tmpl_text)
                ):
                    while line is not None and _is_separator_line(line):
                        line = _next()

                # 템플릿이 불릿인 경우 복제 기준 요소로 기록
                if is_tmpl_bullet:
                    prev_bullet_elem = element

                if line is not None:
                    self._replace_para_text(para, line)
            elif tag == "tbl":
                # ||| 구분 행 단위로 셀을 채운다 — report_parser와 동일 포맷
                # 전체 셀을 미리 수집하여 _Cell GC로 인한 id() 재사용 방지
                table = Table(element, doc)
                all_rows = [list(row.cells) for row in table.rows]
                is_multi_col = (
                    len({id(c._tc) for c in all_rows[0]}) > 1
                    if all_rows else False
                )
                seen = set()
                for row_cells in all_rows:
                    if is_multi_col:
                        # 멀티컬럼 표: ||| 없는 줄과 플레이스홀더 포함 줄을 건너뛰고 실제 데이터 행 사용
                        line = _next()
                        while line is not None and not _is_real_data_line(line):
                            line = _next()
                    else:
                        line = _next()
                    if line is None:
                        break
                    _fill_row_cells(row_cells, line, seen)

                # 표 행보다 이벤트가 많으면 행을 추가하여 채운다
                if is_multi_col:
                    while _is_real_data_line(_peek()):
                        line = _next()
                        new_row = table.add_row()
                        new_row_cells = list(new_row.cells)
                        cell_values = line.split("|||")
                        for i, cell in enumerate(new_row_cells):
                            value = cell_values[i] if i < len(cell_values) else ""
                            for j, para in enumerate(cell.paragraphs):
                                self._replace_para_text(para, value if j == 0 else "")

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

    @staticmethod
    def _replace_para_text(para, new_text: str) -> None:
        """단락 텍스트를 교체한다.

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
        r0.font.size = None
        if is_new_content:
            r0.font.bold = False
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
