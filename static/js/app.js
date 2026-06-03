/**
 * 앱 진입점 — 모달 주입 후 각 모듈을 초기화하고 탭 전환을 설정한다.
 * 모든 다른 JS 파일보다 마지막에 로드되어야 한다.
 */

/** 모달 HTML을 서버에서 가져와 DOM에 주입한다. */
async function injectModals() {
  const res = await fetch('/static/html/modals.html');
  const html = await res.text();
  document.getElementById('modal-root').insertAdjacentHTML('beforeend', html);
}

/** 탭 전환 이벤트를 등록한다. */
function initTabs() {
  document.querySelectorAll('.tab').forEach(tab => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
      document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
      tab.classList.add('active');
      document.getElementById('page-' + tab.dataset.tab).classList.add('active');
      if (tab.dataset.tab === 'history') { loadHistory(); }
      if (tab.dataset.tab === 'manage') { loadReportTypes(); loadApiKeys(); }
      if (tab.dataset.tab === 'rag') { loadRagIncidents(); }
      if (tab.dataset.tab === 'analyze') { loadAllAiSelects(); loadStats(); }
    });
  });
}

/** 앱 전체를 초기화한다. */
async function bootstrap() {
  // 1. 모달 HTML 주입
  await injectModals();

  // 2. 모달 요소가 DOM에 존재하는 시점에 이벤트 리스너 등록
  initAnalyzer();
  initReportTypes();
  initCompletedReports();
  initTabs();

  // 3. 초기 데이터 로드
  loadAllAiSelects();
  loadStats();
}

document.addEventListener('DOMContentLoaded', bootstrap);
