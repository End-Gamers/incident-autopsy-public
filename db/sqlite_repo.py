from __future__ import annotations
import json
import sqlite3
import uuid
from datetime import datetime

from db.base import BaseDBRepo

DB_PATH = "incident_autopsy.db"

# update 허용 컬럼 화이트리스트 — 동적 SQL 컬럼명 삽입을 안전하게 제한한다
_INCIDENT_UPDATE_COLS = frozenset({
    "status", "analysis_result", "report_content",
    "resolution", "rag_context",
    "resolver_role", "resolved_at", "guide_url",
})
_IMPROVEMENT_UPDATE_COLS = frozenset({"title", "description", "assignee", "due_date", "status"})


class SQLiteRepo(BaseDBRepo):
    """SQLite를 사용하는 DB 레포지토리 구현체"""

    def init_db(self):
        """데이터베이스 및 테이블을 초기화하고 RAG 컬럼 마이그레이션을 수행한다."""
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS incident_reports (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    log_filename TEXT NOT NULL,
                    ai_provider TEXT NOT NULL,
                    status TEXT NOT NULL,
                    analysis_result TEXT,
                    report_content TEXT
                );

                CREATE TABLE IF NOT EXISTS api_settings (
                    provider TEXT PRIMARY KEY,
                    api_key TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS report_types (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    template_content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS generated_reports (
                    id TEXT PRIMARY KEY,
                    incident_id TEXT NOT NULL,
                    report_type_id TEXT,
                    report_type_name TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS improvements (
                    id TEXT PRIMARY KEY,
                    incident_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    assignee TEXT DEFAULT '',
                    due_date TEXT DEFAULT '',
                    status TEXT DEFAULT 'open',
                    created_at TEXT NOT NULL
                );
            """)
            # 기존 DB 마이그레이션 — 컬럼이 이미 존재하면 무시
            for col in ("resolution", "rag_context", "resolver_role", "resolved_at", "guide_url"):
                try:
                    conn.execute(
                        f"ALTER TABLE incident_reports ADD COLUMN {col} TEXT DEFAULT NULL"
                    )
                except Exception:
                    pass

    def _connect(self) -> sqlite3.Connection:
        """SQLite 연결을 반환한다."""
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _now() -> str:
        """현재 시각을 ISO 형식 문자열로 반환한다."""
        return datetime.now().isoformat()

    # ── incident_reports ──

    def create_incident(self, data: dict) -> str:
        """장애 분석 이력을 생성하고 생성된 ID를 반환한다.

        Args:
            data: log_filename, ai_provider, status, analysis_result, report_content
        Returns:
            생성된 이력 ID
        """
        incident_id = data.get("id") or str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO incident_reports
                   (id, created_at, log_filename, ai_provider, status,
                    analysis_result, report_content, rag_context)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    incident_id,
                    self._now(),
                    data["log_filename"],
                    data["ai_provider"],
                    data["status"],
                    json.dumps(data.get("analysis_result"), ensure_ascii=False),
                    data.get("report_content"),
                    data.get("rag_context"),
                ),
            )
        return incident_id

    def get_incidents(self) -> list:
        """장애 분석 이력 목록을 최신순으로 반환한다 (보고서 건수 포함).

        Returns:
            이력 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT r.*,
                          COUNT(g.id) AS generated_report_count
                   FROM incident_reports r
                   LEFT JOIN generated_reports g ON g.incident_id = r.id
                   GROUP BY r.id
                   ORDER BY r.created_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

    def get_incident(self, incident_id: str) -> dict | None:
        """특정 장애 분석 이력을 반환한다.

        Args:
            incident_id: 이력 UUID
        Returns:
            이력 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM incident_reports WHERE id = ?", (incident_id,)
            ).fetchone()
        return dict(row) if row else None

    def update_incident(self, incident_id: str, data: dict):
        """장애 분석 이력을 수정한다.

        Args:
            incident_id: 이력 UUID
            data: 수정할 필드 딕셔너리 (허용 컬럼: status, analysis_result, report_content)
        """
        filtered = {k: v for k, v in data.items() if k in _INCIDENT_UPDATE_COLS}
        if not filtered:
            return
        fields = ", ".join(f"{k} = ?" for k in filtered)
        values = list(filtered.values()) + [incident_id]
        with self._connect() as conn:
            conn.execute(
                f"UPDATE incident_reports SET {fields} WHERE id = ?", values
            )

    # ── api_settings ──

    def get_api_key(self, provider: str) -> str | None:
        """특정 AI 제공사의 API 키를 반환한다.

        Args:
            provider: AI 제공사 식별자
        Returns:
            API 키 문자열 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT api_key FROM api_settings WHERE provider = ?", (provider,)
            ).fetchone()
        return row["api_key"] if row else None

    def get_all_api_keys(self) -> dict:
        """저장된 모든 AI API 키를 반환한다 (마스킹 없음).

        Returns:
            제공사별 API 키 딕셔너리
        """
        with self._connect() as conn:
            rows = conn.execute("SELECT provider, api_key FROM api_settings").fetchall()
        return {row["provider"]: row["api_key"] for row in rows}

    def save_api_keys(self, settings: dict):
        """AI API 키를 저장한다. 빈 값이면 해당 키를 삭제한다.

        Args:
            settings: 제공사별 API 키 딕셔너리
        """
        with self._connect() as conn:
            for provider, api_key in settings.items():
                if api_key:
                    conn.execute(
                        """INSERT INTO api_settings (provider, api_key, updated_at)
                           VALUES (?, ?, ?)
                           ON CONFLICT(provider) DO UPDATE SET api_key=?, updated_at=?""",
                        (provider, api_key, self._now(), api_key, self._now()),
                    )
                else:
                    conn.execute(
                        "DELETE FROM api_settings WHERE provider = ?", (provider,)
                    )

    # ── report_types ──

    def create_report_type(self, name: str, content: str) -> str:
        """보고서 타입을 등록하고 생성된 ID를 반환한다.

        Args:
            name: 파일명 (타입명)
            content: 파일 내용 (템플릿)
        Returns:
            생성된 타입 ID
        """
        type_id = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO report_types (id, name, template_content, created_at) VALUES (?, ?, ?, ?)",
                (type_id, name, content, self._now()),
            )
        return type_id

    def get_report_types(self) -> list:
        """등록된 보고서 타입 목록을 최신순으로 반환한다.

        Returns:
            타입 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name, created_at FROM report_types ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_report_type(self, type_id: str) -> dict | None:
        """특정 보고서 타입을 반환한다 (template_content 포함).

        Args:
            type_id: 타입 UUID
        Returns:
            타입 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM report_types WHERE id = ?", (type_id,)
            ).fetchone()
        return dict(row) if row else None

    def delete_report_type(self, type_id: str):
        """보고서 타입을 삭제한다.

        Args:
            type_id: 타입 UUID
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM report_types WHERE id = ?", (type_id,))

    # ── generated_reports ──

    def create_generated_report(
        self, incident_id: str, type_id: str, type_name: str, content: str
    ) -> dict:
        """생성된 보고서를 저장하고 반환한다.

        Args:
            incident_id: 장애 이력 UUID
            type_id: 보고서 타입 UUID
            type_name: 보고서 타입명 스냅샷
            content: 보고서 전문
        Returns:
            저장된 보고서 딕셔너리
        """
        gen_id = str(uuid.uuid4())
        created_at = self._now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO generated_reports
                   (id, incident_id, report_type_id, report_type_name, content, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (gen_id, incident_id, type_id, type_name, content, created_at),
            )
        return {
            "id": gen_id,
            "incident_id": incident_id,
            "report_type_id": type_id,
            "report_type_name": type_name,
            "created_at": created_at,
        }

    def get_generated_reports(self, incident_id: str) -> list:
        """특정 장애 이력의 생성된 보고서 목록을 반환한다.

        Args:
            incident_id: 장애 이력 UUID
        Returns:
            보고서 딕셔너리 리스트 (content 제외)
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, incident_id, report_type_id, report_type_name, created_at
                   FROM generated_reports WHERE incident_id = ?
                   ORDER BY created_at DESC""",
                (incident_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_generated_report(self, incident_id: str, gen_id: str) -> dict | None:
        """생성된 특정 보고서를 반환한다 (content 포함).

        Args:
            incident_id: 장애 이력 UUID
            gen_id: 생성된 보고서 UUID
        Returns:
            보고서 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM generated_reports WHERE id = ? AND incident_id = ?",
                (gen_id, incident_id),
            ).fetchone()
        return dict(row) if row else None

    def delete_generated_report(self, gen_id: str):
        """생성된 보고서를 삭제한다.

        Args:
            gen_id: 생성된 보고서 UUID
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM generated_reports WHERE id = ?", (gen_id,))

    # ── improvements ──

    def create_improvement(self, incident_id: str, data: dict) -> dict:
        """개선방안을 등록하고 생성된 항목을 반환한다.

        Args:
            incident_id: 인시던트 ID
            data: title, description, assignee, due_date, status
        Returns:
            생성된 개선방안 딕셔너리
        """
        item_id = str(uuid.uuid4())
        created_at = self._now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO improvements
                   (id, incident_id, title, description, assignee, due_date, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (item_id, incident_id, data["title"], data.get("description", ""),
                 data.get("assignee", ""), data.get("due_date", ""),
                 data.get("status", "open"), created_at),
            )
        return {"id": item_id, "incident_id": incident_id, "created_at": created_at, **data}

    def get_improvements(self, incident_id: str) -> list:
        """인시던트의 개선방안 목록을 반환한다.

        Args:
            incident_id: 인시던트 ID
        Returns:
            개선방안 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM improvements WHERE incident_id = ? ORDER BY created_at ASC",
                (incident_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def update_improvement(self, item_id: str, data: dict) -> dict | None:
        """개선방안을 수정하고 수정된 항목을 반환한다.

        Args:
            item_id: 개선방안 ID
            data: 수정할 필드 딕셔너리 (허용 컬럼: title, description, assignee, due_date, status)
        Returns:
            수정된 개선방안 딕셔너리 또는 None
        """
        filtered = {k: v for k, v in data.items() if k in _IMPROVEMENT_UPDATE_COLS}
        if not filtered:
            return None
        fields = ", ".join(f"{k} = ?" for k in filtered)
        values = list(filtered.values()) + [item_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE improvements SET {fields} WHERE id = ?", values)
            row = conn.execute("SELECT * FROM improvements WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None

    def get_improvement(self, item_id: str) -> dict | None:
        """특정 개선방안 항목을 반환한다.

        Args:
            item_id: 개선방안 ID
        Returns:
            개선방안 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM improvements WHERE id = ?", (item_id,)
            ).fetchone()
        return dict(row) if row else None

    def delete_improvement(self, item_id: str) -> bool:
        """개선방안을 삭제한다.

        Args:
            item_id: 개선방안 ID
        Returns:
            삭제 성공 여부
        """
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM improvements WHERE id = ?", (item_id,))
        return cursor.rowcount > 0

    def get_incidents_filtered(
        self, status: str | None = None, q: str | None = None,
        limit: int = 20, offset: int = 0
    ) -> tuple[list, int]:
        """필터·페이지네이션을 DB 레벨에서 처리하여 이력 목록과 전체 건수를 반환한다.

        Args:
            status: 상태 필터 (None이면 전체)
            q: 로그 파일명 검색어 (부분 일치)
            limit: 페이지당 항목 수
            offset: 페이지 오프셋
        Returns:
            (이력 리스트, 전체 건수) 튜플
        """
        where, params = [], []
        if status:
            where.append("r.status = ?")
            params.append(status)
        if q:
            where.append("r.log_filename LIKE ?")
            params.append(f"%{q}%")

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""

        with self._connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM incident_reports r {where_sql}", params
            ).fetchone()[0]

            rows = conn.execute(
                f"""SELECT r.*, COUNT(g.id) AS generated_report_count
                    FROM incident_reports r
                    LEFT JOIN generated_reports g ON g.incident_id = r.id
                    {where_sql}
                    GROUP BY r.id
                    ORDER BY r.created_at DESC
                    LIMIT ? OFFSET ?""",
                params + [limit, offset],
            ).fetchall()

        return [dict(row) for row in rows], total

    def get_incidents_stats(self) -> dict:
        """상태별·AI 제공사별·일별 집계를 DB 쿼리로 반환한다.

        Returns:
            {"by_status": {...}, "by_provider": {...}, "total": int,
             "daily": [{"date": "YYYY-MM-DD", "total": N, "error": N, "ok": N}, ...]} 딕셔너리
        """
        with self._connect() as conn:
            status_rows = conn.execute(
                "SELECT status, COUNT(*) as cnt FROM incident_reports GROUP BY status"
            ).fetchall()
            provider_rows = conn.execute(
                "SELECT ai_provider, COUNT(*) as cnt FROM incident_reports GROUP BY ai_provider"
            ).fetchall()
            total = conn.execute("SELECT COUNT(*) FROM incident_reports").fetchone()[0]
            # 최근 30일 일별 집계 — 오류(error)/정상(completed+approved+pending) 구분
            daily_rows = conn.execute("""
                SELECT
                    substr(created_at, 1, 10) AS date,
                    COUNT(*) AS total,
                    SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS error_cnt,
                    SUM(CASE WHEN status != 'error' THEN 1 ELSE 0 END) AS ok_cnt
                FROM incident_reports
                WHERE created_at >= date('now', '-29 days')
                GROUP BY date
                ORDER BY date ASC
            """).fetchall()

        return {
            "total": total,
            "by_status": {row["status"]: row["cnt"] for row in status_rows},
            "by_provider": {row["ai_provider"]: row["cnt"] for row in provider_rows},
            "daily": [
                {"date": r["date"], "total": r["total"], "error": r["error_cnt"], "ok": r["ok_cnt"]}
                for r in daily_rows
            ],
        }
