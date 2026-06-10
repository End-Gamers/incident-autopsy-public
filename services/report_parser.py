import io
import os

import docx

ALLOWED_EXTENSIONS = {".md", ".txt", ".docx"}


class ReportParser:
    """보고서 양식 파일(.md, .txt, .docx)을 텍스트로 변환하는 파서"""

    def parse(self, file_content: bytes, filename: str) -> str:
        """보고서 양식 파일을 읽어 텍스트로 변환한다.

        Args:
            file_content: 업로드된 파일의 바이트 데이터
            filename: 파일명 (확장자 유효성 검사에 사용)
        Returns:
            파싱된 텍스트
        Raises:
            ValueError: 지원하지 않는 파일 형식인 경우
        """
        ext = os.path.splitext(filename)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(".md, .txt, .docx 파일만 업로드 가능합니다.")

        if ext == ".docx":
            return self._parse_docx(file_content)
        return self._parse_text(file_content)

    def _parse_docx(self, content: bytes) -> str:
        """Word 문서에서 텍스트를 추출한다.
        body 단락과 테이블 셀을 문서 순서대로 순회한다 (ReportFileGenerator와 동일 순서 유지).

        Args:
            content: .docx 파일 바이트
        Returns:
            단락·셀 단위로 결합된 텍스트
        """
        doc = docx.Document(io.BytesIO(content))
        return "\n".join(self._iter_docx_texts(doc))

    @staticmethod
    def _iter_docx_texts(doc) -> list[str]:
        """doc.element.body를 순회하며 단락과 테이블 셀 텍스트를 순서대로 반환한다.

        Args:
            doc: python-docx Document 객체
        Returns:
            텍스트 문자열 리스트
        """
        from docx.text.paragraph import Paragraph
        from docx.table import Table

        texts = []
        for element in doc.element.body:
            tag = element.tag.split("}")[-1] if "}" in element.tag else element.tag
            if tag == "p":
                texts.append(Paragraph(element, doc).text)
            elif tag == "tbl":
                # 표 행을 ||| 구분 한 줄로 출력 — ReportFileGenerator와 동일 포맷 유지
                # 전체 셀을 미리 수집하여 _Cell GC로 인한 id() 재사용 방지
                table = Table(element, doc)
                all_rows = [list(row.cells) for row in table.rows]
                seen = set()
                for row_cells in all_rows:
                    row_texts = []
                    for cell in row_cells:
                        cid = id(cell._tc)
                        if cid in seen:
                            continue
                        seen.add(cid)
                        row_texts.append(" ".join(p.text for p in cell.paragraphs).strip())
                    texts.append("|||".join(row_texts))
        return texts

    def _parse_text(self, content: bytes) -> str:
        """텍스트 파일을 UTF-8 또는 CP949로 디코딩한다.

        Args:
            content: .md 또는 .txt 파일 바이트
        Returns:
            디코딩된 텍스트
        """
        try:
            return content.decode("utf-8")
        except UnicodeDecodeError:
            return content.decode("cp949", errors="replace")
