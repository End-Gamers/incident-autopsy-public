from __future__ import annotations

import io
import pathlib
import re

# 표 행에서 날짜·시간 포맷 플레이스홀더 패턴 (AI가 재생성하는 원본 포맷 문자열)
_CELL_PLACEHOLDER_RE = re.compile(r"'YY\.MM\.DD\.|hh:mm\.")

# KB 폰트 경로 (프로젝트 루트의 fonts 디렉토리 기준)
_FONT_DIR = pathlib.Path(__file__).parent.parent / "fonts"
_KBFG_LIGHT = str(_FONT_DIR / "KBFGText-Light.otf")
_KBFG_MEDIUM = str(_FONT_DIR / "KBFGText-Medium.otf")
_KBFG_NAME = "KBFGText"


class ReportFileGenerator:
    """완성 보고서 텍스트를 지정된 파일 형식(bytes)으로 변환하는 서비스.
    template_bytes가 제공되면 원본 서식(정렬·폰트·볼드 등)을 보존하여 채운다."""

    def generate(
        self, content: str, file_mime: str, template_bytes: bytes | None = None
    ) -> tuple[bytes, str]:
        """보고서 텍스트를 파일 바이트와 MIME 타입으로 변환한다.

        Args:
            content: AI가 채운 완성 보고서 텍스트
            file_mime: 출력 파일 MIME 타입 (docx/pdf/txt)
            template_bytes: 원본 양식 파일 바이트 (서식 보존용, 선택)
        Returns:
            (파일 바이트, 실제 MIME 타입) 튜플
        """
        if "wordprocessingml" in (file_mime or ""):
            if template_bytes:
                return self._fill_docx_template(template_bytes, content), file_mime
            return self._to_docx(content), file_mime
        elif "pdf" in (file_mime or ""):
            return self._to_pdf(content), "application/pdf"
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

        content = self._clean_content(content)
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
                # 텍스트 없는 장식 단락(구분선 바 등)은 AI 출력 줄을 소비하지 않고 건너뜀
                if not tmpl_text.strip():
                    continue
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
        """단락 텍스트를 교체한다. 새 run에 KB 폰트를 적용한다.

        Args:
            para: python-docx Paragraph 객체
            new_text: 교체할 텍스트
        """
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        original_text = para.text
        is_new_content = new_text.strip() and new_text != original_text

        if not para.runs:
            if new_text:
                run = para.add_run(new_text)
                run.font.name = _KBFG_NAME
                rpr = run._r.get_or_add_rPr()
                rFonts = OxmlElement('w:rFonts')
                rFonts.set(qn('w:ascii'), _KBFG_NAME)
                rFonts.set(qn('w:hAnsi'), _KBFG_NAME)
                rFonts.set(qn('w:eastAsia'), _KBFG_NAME)
                rpr.insert(0, rFonts)
                if is_new_content:
                    run.font.bold = False
            return

        r0 = para.runs[0]
        r0.text = new_text
        if is_new_content:
            r0.font.bold = False
        # KB 폰트 적용 (runs 있는 분기)
        r0.font.name = _KBFG_NAME
        rpr = r0._r.get_or_add_rPr()
        existing_rFonts = rpr.find(qn('w:rFonts'))
        if existing_rFonts is None:
            rFonts = OxmlElement('w:rFonts')
            rFonts.set(qn('w:ascii'), _KBFG_NAME)
            rFonts.set(qn('w:hAnsi'), _KBFG_NAME)
            rFonts.set(qn('w:eastAsia'), _KBFG_NAME)
            rpr.insert(0, rFonts)
        else:
            existing_rFonts.set(qn('w:ascii'), _KBFG_NAME)
            existing_rFonts.set(qn('w:hAnsi'), _KBFG_NAME)
            existing_rFonts.set(qn('w:eastAsia'), _KBFG_NAME)
        for run in para.runs[1:]:
            run.text = ""

    # ── 서식 없이 새 문서 생성 (폴백) ────────────────────────

    @staticmethod
    def _clean_content(content: str) -> str:
        """HTML/Markdown 마크업을 제거하여 docx/PDF 렌더링용 순수 텍스트로 변환한다.

        처리 순서:
        1. 코드 펜스(```html ... ```) 벗기기
        2. HTML 태그 제거 및 엔티티 디코딩
        3. Markdown 표 행(|---|) 제거
        4. Markdown 헤더 기호(# / ##) 제거
        5. Markdown 강조(**/__ 등) 제거

        Args:
            content: AI가 반환한 원본 텍스트
        Returns:
            정제된 순수 텍스트
        """
        import html

        text = content.strip()

        # 1. 코드 펜스 제거 (```html ... ``` 또는 ``` ... ```)
        text = re.sub(r'^```[a-zA-Z]*\n?', '', text, flags=re.MULTILINE)
        text = re.sub(r'\n?```$', '', text, flags=re.MULTILINE)
        text = text.strip()

        # 2. HTML 태그 제거 → 안쪽 텍스트만 남김 (span/strong/code는 내용 보존)
        text = re.sub(r'<br\s*/?>', '\n', text, flags=re.IGNORECASE)
        text = re.sub(r'<[^>]+>', '', text)
        # HTML 엔티티 디코딩 (&nbsp; → 공백 등)
        text = html.unescape(text)
        text = text.replace('\xa0', ' ')

        # 3. Markdown 표 구분선 행(|---|) 제거
        lines = []
        for line in text.split('\n'):
            if re.match(r'^[\s|:\-]+$', line) and '|' in line and '-' in line:
                continue
            lines.append(line)
        text = '\n'.join(lines)

        # 4. Markdown 헤더 기호 제거 (# 제목 → 제목)
        text = re.sub(r'^#{1,6}\s+', '', text, flags=re.MULTILINE)

        # 5. Markdown 표 행 파이프 처리 (| 항목 | 내용 | → 항목 / 내용)
        def _pipe_to_slash(m):
            parts = [p.strip() for p in m.group(0).split('|') if p.strip()]
            return ' / '.join(parts) if parts else ''
        text = re.sub(r'^\|.+\|$', _pipe_to_slash, text, flags=re.MULTILINE)

        # 6. Markdown 볼드/이탤릭 기호 제거 (**text** / __text__ / *text* / _text_)
        text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
        text = re.sub(r'__(.+?)__', r'\1', text)
        text = re.sub(r'\*(.+?)\*', r'\1', text)
        text = re.sub(r'_(.+?)_', r'\1', text)

        # 7. Python 리스트 문자열 변환 (['item1', 'item2'] → 항목별 줄바꿈)
        def _py_list_to_lines(m):
            raw = m.group(0)
            # 문자열 아이템 추출 ('...' 또는 "...")
            items = re.findall(r"['\"](.+?)['\"](?:,|$|\s*\])", raw)
            if items:
                return '\n'.join(f"- {it}" for it in items)
            return raw
        text = re.sub(r"\[(?:\s*['\"].+?['\"]\s*,?\s*)+\]", _py_list_to_lines, text, flags=re.DOTALL)

        return text

    def _to_docx(self, content: str) -> bytes:
        """텍스트를 KB 스타일 .docx 파일 바이트로 변환한다 (PDF와 동일한 레이아웃).
        CONFIDENTIAL 헤더·퍼플 섹션·표·인용 블록 등 PDF 구조를 Word에서 재현한다.

        Args:
            content: 보고서 전문 텍스트 (HTML/Markdown 포함 가능)
        Returns:
            .docx 파일 바이트
        """
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt, Cm, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        is_md = bool(re.search(r'^#{1,3}\s', content, re.MULTILINE))
        content = self._clean_html_for_pdf(content)

        doc = Document()

        # 문서 여백
        for section in doc.sections:
            section.left_margin = Cm(2.5)
            section.right_margin = Cm(2.5)
            section.top_margin = Cm(2.8)
            section.bottom_margin = Cm(2.5)

        # Normal 스타일 기본 폰트
        normal = doc.styles["Normal"]
        normal.font.name = _KBFG_NAME
        normal.font.size = Pt(9.5)
        try:
            normal.element.rPr.rFonts.set(qn('w:eastAsia'), _KBFG_NAME)
        except Exception:
            pass

        PURPLE = RGBColor(0x5E, 0x4A, 0x9B)
        DARK = RGBColor(0x33, 0x33, 0x33)
        GRAY = RGBColor(0x78, 0x78, 0x78)
        PURPLE_HEX = "5E4A9B"
        GRAY_BG_HEX = "EBEBF2"

        def _kb_run(para, text, size=9.5, bold=False, color=None):
            """KB 폰트가 적용된 run을 단락에 추가한다."""
            run = para.add_run(text)
            run.font.name = _KBFG_NAME
            run.font.size = Pt(size)
            run.bold = bold
            if color:
                run.font.color.rgb = color
            rpr = run._r.get_or_add_rPr()
            rF = OxmlElement('w:rFonts')
            rF.set(qn('w:ascii'), _KBFG_NAME)
            rF.set(qn('w:hAnsi'), _KBFG_NAME)
            rF.set(qn('w:eastAsia'), _KBFG_NAME)
            rpr.insert(0, rF)
            return run

        def _sp(para, before=0, after=3, line_pt=14):
            """단락 간격과 줄간격을 설정한다."""
            fmt = para.paragraph_format
            fmt.space_before = Pt(before)
            fmt.space_after = Pt(after)
            fmt.line_spacing = Pt(line_pt)

        def _left_border(para, color_hex, sz="12", space="6"):
            """단락 왼쪽에 색상 경계선을 추가한다."""
            pPr = para._p.get_or_add_pPr()
            pBdr = OxmlElement('w:pBdr')
            left = OxmlElement('w:left')
            left.set(qn('w:val'), 'single')
            left.set(qn('w:sz'), sz)
            left.set(qn('w:space'), space)
            left.set(qn('w:color'), color_hex)
            pBdr.append(left)
            pPr.append(pBdr)

        def _bottom_border(para, color_hex, sz="6"):
            """단락 하단에 수평 경계선을 추가한다."""
            pPr = para._p.get_or_add_pPr()
            pBdr = OxmlElement('w:pBdr')
            btm = OxmlElement('w:bottom')
            btm.set(qn('w:val'), 'single')
            btm.set(qn('w:sz'), sz)
            btm.set(qn('w:space'), '1')
            btm.set(qn('w:color'), color_hex)
            pBdr.append(btm)
            pPr.append(pBdr)

        def _cell_bg(cell, hex_color):
            """표 셀 배경색을 설정한다."""
            tc_pr = cell._tc.get_or_add_tcPr()
            shd = OxmlElement('w:shd')
            shd.set(qn('w:fill'), hex_color)
            shd.set(qn('w:val'), 'clear')
            tc_pr.append(shd)

        def section_header(text):
            """퍼플 섹션 헤더 + 하단 경계선을 추가한다."""
            p = doc.add_paragraph()
            _sp(p, 12, 2, 17)
            _kb_run(p, text, size=11.5, bold=True, color=PURPLE)
            _bottom_border(p, PURPLE_HEX, sz="6")
            sp = doc.add_paragraph()
            _sp(sp, 0, 3)

        def render_table(rows):
            """마크다운 테이블을 Word 표로 변환한다."""
            if not rows:
                return
            n = max(len(r) for r in rows)
            tbl = doc.add_table(rows=len(rows), cols=n)
            tbl.style = 'Table Grid'
            for ri, row in enumerate(rows):
                cells = (row + [''] * n)[:n]
                for ci, txt in enumerate(cells):
                    cell = tbl.cell(ri, ci)
                    cell.text = ''
                    if ri == 0:
                        _cell_bg(cell, GRAY_BG_HEX)
                    p = cell.paragraphs[0]
                    _sp(p, 1, 1, 13)
                    _kb_run(p, txt, size=9, bold=(ri == 0))
            sp = doc.add_paragraph()
            _sp(sp, 0, 4)

        lines = content.split('\n')

        # 헤더 블록 사전 식별: PDF와 동일한 로직으로 제목/부제목 줄 판별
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

            # 빈 줄
            if not stripped:
                p = doc.add_paragraph()
                _sp(p, 0, 2)
                i += 1
                continue

            # CONFIDENTIAL 줄 — 중앙 회색 소자
            if 'CONFIDENTIAL' in stripped and '대외비' in stripped:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _sp(p, 0, 2, 13)
                _kb_run(p, stripped, size=7.5, color=RGBColor(0xA0, 0xA0, 0xA0))
                i += 1
                continue

            # 헤더 블록: 사전 식별된 평문 제목/부제목
            if i in header_roles:
                role = header_roles[i]
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                if role == 'title':
                    _sp(p, 6, 4, 26)
                    _kb_run(p, stripped, size=20, bold=True, color=DARK)
                else:
                    _sp(p, 2, 8, 18)
                    _kb_run(p, stripped, size=13, bold=True, color=DARK)
                i += 1
                continue

            # H1 — 문서 제목 (마크다운 # prefix)
            if is_md and re.match(r'^# (?!#)', stripped):
                text = stripped[2:].strip()
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _sp(p, 6, 4, 26)
                _kb_run(p, text, size=20, bold=True, color=DARK)
                i += 1
                continue

            # H2 — 로마 숫자 섹션 or 부제목
            if is_md and re.match(r'^## (?!#)', stripped):
                text = stripped[3:].strip()
                if re.match(r'^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]', text):
                    section_header(text)
                else:
                    p = doc.add_paragraph()
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    _sp(p, 2, 8, 18)
                    _kb_run(p, text, size=13, bold=True, color=DARK)
                i += 1
                continue

            # H3 — 소제목
            if is_md and re.match(r'^### ', stripped):
                text = stripped[4:].strip()
                p = doc.add_paragraph()
                _sp(p, 6, 2, 15)
                _kb_run(p, text, size=10, bold=True, color=DARK)
                i += 1
                continue

            # 수평 구분선
            if re.match(r'^[-=]{3,}$', stripped):
                p = doc.add_paragraph()
                _sp(p, 2, 4)
                _bottom_border(p, 'B4B4B4', sz='4')
                i += 1
                continue

            # 마크다운 테이블 (|...|)
            if stripped.startswith('|'):
                tbl_rows = []
                while i < len(lines) and lines[i].strip().startswith('|'):
                    rs = lines[i].strip()
                    if not re.match(r'^[\s|:\-]+$', rs):
                        tbl_rows.append([c.strip() for c in rs.strip('|').split('|')])
                    i += 1
                render_table(tbl_rows)
                continue

            # 인용 블록 (> ...)
            if stripped.startswith('> '):
                bq = []
                while i < len(lines) and lines[i].strip().startswith('> '):
                    bq.append(lines[i].strip()[2:])
                    i += 1
                for bq_line in bq:
                    p = doc.add_paragraph()
                    _sp(p, 1, 1, 14)
                    p.paragraph_format.left_indent = Cm(0.6)
                    _kb_run(p, bq_line, size=9.5, color=RGBColor(0x50, 0x50, 0x50))
                    _left_border(p, PURPLE_HEX, sz='12', space='8')
                sp = doc.add_paragraph()
                _sp(sp, 0, 3)
                continue

            # 불릿 항목 (- 또는 *)
            if re.match(r'^[-*]\s', stripped):
                p = doc.add_paragraph()
                _sp(p, 1, 1, 14)
                p.paragraph_format.left_indent = Cm(0.5)
                _kb_run(p, '• ' + stripped[2:].strip(), size=9.5)
                i += 1
                continue

            # 번호 항목 (1. / 2. )
            if re.match(r'^\s*\d+[.)]\s', stripped):
                p = doc.add_paragraph()
                _sp(p, 2, 2, 14)
                p.paragraph_format.left_indent = Cm(0.3)
                _kb_run(p, stripped, size=9.5)
                i += 1
                continue

            # [섹션명] 형식 (DEFAULT_TEMPLATE) — 단순 대괄호 묶음만
            _inner = stripped[1:-1] if len(stripped) >= 2 else ''
            if (stripped.startswith('[') and stripped.endswith(']')
                    and not re.match(r'^\[https?:', stripped)
                    and '[' not in _inner
                    and len(stripped) <= 20):
                section_header(stripped)
                i += 1
                continue

            # 메타 정보 줄 (중앙 회색)
            if any(kw in stripped for kw in ('분석 일시', '로그 파일', '분석 AI', '심각도', '보고 일시')):
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _sp(p, 1, 1, 13)
                _kb_run(p, stripped, size=8.5, color=GRAY)
                i += 1
                continue

            # 파이프 구분 메타 (｜ 사용)
            if '｜' in stripped:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _sp(p, 1, 1, 13)
                _kb_run(p, stripped, size=8.5, color=GRAY)
                i += 1
                continue

            # 이탤릭 텍스트 (*text*)
            if re.match(r'^\*.+\*$', stripped):
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _sp(p, 1, 1, 13)
                _kb_run(p, stripped.strip('*'), size=8.5, color=GRAY)
                i += 1
                continue

            # 기본 보고서 제목 (DEFAULT_TEMPLATE 형식)
            if stripped == '장애 분석 보고서' and not is_md:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _sp(p, 0, 2, 13)
                _kb_run(p, 'CONFIDENTIAL  ·  대외비', size=7.5, color=RGBColor(0xA0, 0xA0, 0xA0))
                p2 = doc.add_paragraph()
                p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _sp(p2, 4, 6, 28)
                _kb_run(p2, '전산 장애 발생 보고', size=20, bold=True, color=DARK)
                i += 1
                continue

            # 면책 주석·보고 책임 줄 — 중앙 회색 소자
            if any(kw in stripped for kw in ('본 보고서는', '내용의 정확성은', '무단 배포', '보고 책임')):
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _sp(p, 1, 1, 13)
                _kb_run(p, stripped, size=8.5, color=GRAY)
                i += 1
                continue

            # 일반 텍스트
            p = doc.add_paragraph()
            _sp(p, 1, 3, 14)
            _kb_run(p, stripped, size=9.5)
            i += 1

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    # ── PDF 생성 ──────────────────────────────────────────────

    @staticmethod
    def _clean_html_for_pdf(content: str) -> str:
        """HTML 태그만 제거하고 Markdown 문법은 보존한다 (PDF 렌더러용).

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
        # Markdown 볼드/언더스코어 볼드 제거
        text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
        text = re.sub(r'__(.+?)__', r'\1', text)
        def _py_list(m):
            items = re.findall(r"['\"](.+?)['\"](?:,|$|\s*\])", m.group(0))
            return '\n'.join(f"- {it}" for it in items) if items else m.group(0)
        text = re.sub(r"\[(?:\s*['\"].+?['\"]\s*,?\s*)+\]", _py_list, text, flags=re.DOTALL)
        return text

    def _to_pdf(self, content: str) -> bytes:
        """보고서 텍스트를 KB 스타일 PDF 바이너리로 변환한다.
        마크다운(report_v2.md 형식)과 DEFAULT_TEMPLATE 형식 모두 처리한다.

        Args:
            content: 보고서 전문 텍스트 (마크다운 또는 [섹션] 형식)
        Returns:
            .pdf 파일 바이트
        """
        from fpdf import FPDF, XPos, YPos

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

                # 행 높이 사전 계산: 가장 많은 줄이 필요한 셀 기준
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
                    # 1. 전체 행 높이(row_h)만큼 배경+테두리를 rect으로 먼저 그리기
                    pdf.rect(x, row_y, cw, row_h, style='FD')
                    # 2. 텍스트만 multi_cell로 (테두리·채우기 없음)
                    pdf.set_xy(x + 1, row_y + 1)
                    pdf.multi_cell(cw - 2, line_h, txt, border=0, fill=False,
                                   new_x=XPos.LMARGIN, new_y=YPos.TOP)
                    x += cw
                pdf.set_y(row_y + row_h)
            pdf.ln(2)

        lines = content.split('\n')

        # 헤더 블록 사전 식별: CONFIDENTIAL 이후 제목/부제목 줄 판별
        # AI가 # 마커 없이 평문으로 쓴 경우를 커버한다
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
            # 메타 구분선·파이프·로마 숫자 섹션 도달 시 헤더 블록 종료
            if '｜' in _s or re.match(r'^[-=]{3,}$', _s):
                break
            if re.match(r'^#{1,2}\s+[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]', _s):
                break
            # 마크다운 헤더 마커가 있으면 H1/H2 핸들러에 위임
            if re.match(r'^#{1,3}\s', _s):
                if not _title_found and re.match(r'^# (?!#)', _s):
                    _title_found = True
                elif _title_found:
                    break
                continue
            # 평문 제목/부제목 식별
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

            # 빈 줄
            if not stripped:
                pdf.ln(3)
                i += 1
                continue

            # CONFIDENTIAL · 대외비 줄 — 중앙 정렬 회색 소자
            if 'CONFIDENTIAL' in stripped and '대외비' in stripped:
                sf(7.5, False, (160, 160, 160))
                pdf.cell(w, 5, stripped, align='C',
                         new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(1)
                i += 1
                continue

            # 헤더 블록: 사전 식별된 제목/부제목 줄 (마크다운 마커 없이 쓰인 경우)
            if i in header_roles:
                role = header_roles[i]
                if role == 'title':
                    pdf.ln(2)
                    sf(20, True, DARK)
                    pdf.multi_cell(w, 11, stripped, align='C',
                                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                    pdf.ln(2)
                else:  # subtitle
                    pdf.ln(1)
                    sf(13, True, DARK)
                    pdf.multi_cell(w, 8, stripped, align='C',
                                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                    pdf.ln(3)
                i += 1
                continue

            # H1 — 문서 제목 (마크다운), CONFIDENTIAL은 별도 줄에서 처리
            if is_md and re.match(r'^# (?!#)', stripped):
                text = stripped[2:].strip()
                sf(20, True, DARK)
                pdf.multi_cell(w, 11, text, align='C',
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(2)
                i += 1
                continue

            # H2 — 로마 숫자 섹션 or 부제목 (마크다운)
            if is_md and re.match(r'^## (?!#)', stripped):
                text = stripped[3:].strip()
                if re.match(r'^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]', text):
                    section_header(text)
                else:
                    pdf.ln(1)
                    sf(13, True, DARK)
                    pdf.multi_cell(w, 8, text, align='C',
                                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                    pdf.ln(2)
                i += 1
                continue

            # H3 — 소제목 (마크다운)
            if is_md and re.match(r'^### ', stripped):
                text = stripped[4:].strip()
                pdf.ln(3)
                sf(10, True, DARK)
                pdf.multi_cell(w, 6, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(1)
                i += 1
                continue

            # 수평 구분선
            if re.match(r'^[-=]{3,}$', stripped):
                pdf.ln(2)
                hrule((180, 180, 180), 0.5)
                pdf.ln(5)
                i += 1
                continue

            # 마크다운 테이블 (|...|)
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

            # 인용 블록 (> ...)
            if stripped.startswith('> '):
                bq = []
                while i < len(lines) and lines[i].strip().startswith('> '):
                    bq.append(lines[i].strip()[2:])
                    i += 1
                y0 = pdf.get_y()
                pdf.set_x(22 + 5)
                sf(9.5, False, (80, 80, 80))
                pdf.multi_cell(w - 5, 6, '\n'.join(bq),
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                y1 = pdf.get_y()
                pdf.set_draw_color(*PURPLE)
                pdf.set_line_width(1.2)
                pdf.line(22, y0, 22, y1)
                pdf.set_draw_color(0, 0, 0)
                pdf.set_line_width(0.2)
                pdf.ln(2)
                continue

            # 불릿 항목 (- 또는 *)
            if re.match(r'^[-*]\s', stripped):
                sf(9.5, False, DARK)
                pdf.set_x(22 + 5)
                pdf.multi_cell(w - 5, 6, '• ' + stripped[2:].strip(),
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            # 번호 항목 (1. / 2. )
            if re.match(r'^\s*\d+[.)]\s', stripped):
                sf(9.5, False, DARK)
                pdf.set_x(22 + 3)
                pdf.multi_cell(w - 3, 6, stripped,
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            # [섹션명] 형식 (DEFAULT_TEMPLATE) — 단순 대괄호 묶음만
            # 중첩 대괄호([0554][14:21:01]...)나 긴 줄은 로그/코드로 간주하여 제외
            _inner = stripped[1:-1] if len(stripped) >= 2 else ''
            if (stripped.startswith('[') and stripped.endswith(']')
                    and not re.match(r'^\[https?:', stripped)
                    and '[' not in _inner
                    and len(stripped) <= 20):
                section_header(stripped)
                i += 1
                continue

            # 메타 정보 줄 (중앙 정렬 회색)
            if any(kw in stripped for kw in
                   ('분석 일시', '로그 파일', '분석 AI', '심각도', '보고 일시')):
                sf(8.5, False, GRAY)
                pdf.multi_cell(w, 5, stripped, align='C',
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            # 파이프 구분 메타 (｜ 사용)
            if '｜' in stripped:
                sf(8.5, False, GRAY)
                pdf.multi_cell(w, 5, stripped, align='C',
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            # 이탤릭 텍스트 (*text*)
            if re.match(r'^\*.+\*$', stripped):
                sf(8.5, False, GRAY)
                pdf.multi_cell(w, 5, stripped.strip('*'), align='C',
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            # 기본 보고서 제목 (DEFAULT_TEMPLATE 형식)
            if stripped == '장애 분석 보고서' and not is_md:
                sf(7.5, False, (160, 160, 160))
                pdf.cell(w, 5, 'CONFIDENTIAL  ·  대외비', align='C',
                         new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(1)
                sf(20, True, DARK)
                pdf.multi_cell(w, 11, '전산 장애 발생 보고', align='C',
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.ln(3)
                i += 1
                continue

            # 면책 주석·보고 책임 줄 — 중앙 회색 소자
            if any(kw in stripped for kw in ('본 보고서는', '내용의 정확성은', '무단 배포', '보고 책임')):
                sf(8.5, False, GRAY)
                pdf.multi_cell(w, 5, stripped, align='C',
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
                i += 1
                continue

            # 일반 텍스트
            sf(9.5, False, DARK)
            pdf.multi_cell(w, 6, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode="CHAR")
            i += 1

        return bytes(pdf.output())
