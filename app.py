from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

app = FastAPI(title="incident-autopsy")

app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def index():
    """루트 경로 접근 시 메인 화면(index.html)을 반환한다."""
    return FileResponse("static/index.html")


@app.post("/api/analyze")
def analyze():
    """로그 파일을 업로드받아 AI 분석을 실행하고 결과를 반환한다."""
    pass


@app.get("/api/reports")
def get_reports():
    """저장된 장애 분석 이력 목록을 최신순으로 반환한다."""
    pass


@app.get("/api/reports/{report_id}")
def get_report(report_id: str):
    """특정 장애 분석 보고서의 상세 내용을 반환한다.

    Args:
        report_id: 보고서 고유 식별자 (UUID)
    """
    pass


@app.post("/api/reports")
def save_report():
    """분석 완료된 결과를 이력으로 저장한다."""
    pass


@app.get("/api/settings")
def get_settings():
    """저장된 AI API 키 목록을 마스킹 처리하여 반환한다."""
    pass


@app.post("/api/settings")
def save_settings():
    """AI API 키를 저장한다."""
    pass


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
