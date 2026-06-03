/** 제공사별 표시명·차트 색상 통합 설정 */
const PROVIDERS = {
  claude:  { label: 'Claude',                  color: '#5B21B6' },
  groq:    { label: 'Groq',                    color: '#7C3AED' },
  bedrock: { label: 'Bedrock (Claude Sonnet)', color: '#A78BFA' },
};

/** 하위 호환용 레이블 맵 */
const PROVIDER_LABEL = Object.fromEntries(
  Object.entries(PROVIDERS).map(([k, v]) => [k, v.label])
);

/** 제공사 표시명을 반환한다.
 * @param {string} key - 제공사 식별자
 * @returns {string}
 */
const providerLabel = key => PROVIDERS[key]?.label || key;

/** 제공사 차트 색상을 반환한다.
 * @param {string} key - 제공사 식별자
 * @returns {string}
 */
const providerColor = key => PROVIDERS[key]?.color || '#94A3B8';

/** HTML 특수문자를 이스케이프한다.
 * @param {string} str
 * @returns {string}
 */
function escHtml(str) {
  return String(str).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

/** Date 객체를 MM-DD 형식으로 반환한다. */
function formatDate(dt) {
  return `${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')}`;
}

/** Date 객체를 YYYY-MM-DD HH:MM 형식으로 반환한다. */
function formatDateTime(dt) {
  return `${dt.getFullYear()}-${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')} ${String(dt.getHours()).padStart(2,'0')}:${String(dt.getMinutes()).padStart(2,'0')}`;
}

/** 상태 문자열을 뱃지 HTML로 반환한다. */
function renderStatusBadge(status) {
  return {
    completed: '<span class="badge badge-completed">완료</span>',
    failed:    '<span class="badge badge-failed">실패</span>',
    analyzing: '<span class="badge badge-analyzing">분석 중</span>',
  }[status] || status;
}

/** 화면 하단에 토스트 알림을 표시한다.
 * @param {string} message
 * @param {'success'|'error'|'info'} type
 */
function showToast(message, type = 'success') {
  const container = document.getElementById('toastContainer');
  const toast = document.createElement('div');
  toast.className = `toast toast-${type}`;
  toast.innerHTML = `<span class="toast-icon">${type==='success'?'✓':type==='error'?'✕':'ℹ'}</span><span>${message}</span>`;
  container.appendChild(toast);
  requestAnimationFrame(() => toast.classList.add('show'));
  setTimeout(() => {
    toast.classList.remove('show');
    setTimeout(() => toast.remove(), 320);
  }, 3000);
}

/** 지정된 모달 오버레이를 닫는다.
 * @param {string} id
 */
function closeModal(id) { document.getElementById(id).classList.remove('open'); }

/** 오버레이 배경 클릭 시 모달을 닫는다.
 * @param {MouseEvent} e
 * @param {string} id
 */
function closeOverlay(e, id) { if (e.target === document.getElementById(id)) closeModal(id); }

/** AI 분석 결과를 그리드 HTML로 렌더링한다.
 * @param {Object|string} ar - 분석 결과
 * @returns {string}
 */
function renderAnalysisGrid(ar) {
  if (!ar) return '<div style="color:#8B8FA8;font-size:13px;">분석 결과가 없습니다.</div>';
  if (typeof ar === 'string') {
    try { ar = JSON.parse(ar); } catch { return '<div style="color:#8B8FA8;font-size:13px;">분석 결과를 파싱할 수 없습니다.</div>'; }
  }

  const severityLabel = { critical: '위험', high: '높음', medium: '보통', low: '낮음' };
  const sev = (ar.severity || '').toLowerCase();
  const severityBadge = sev
    ? `<span class="badge badge-${sev}" style="margin-left:8px;">${ar.severity} (${severityLabel[sev] || ar.severity})</span>`
    : '';

  const actionItemsHtml = Array.isArray(ar.action_items) && ar.action_items.length
    ? `<ul class="action-list">${ar.action_items.map((item, i) =>
        `<li data-num="${i+1}">${escHtml(item)}</li>`).join('')}</ul>`
    : `<span style="color:#4A4D5E;">-</span>`;

  const componentsHtml = Array.isArray(ar.affected_components) && ar.affected_components.length
    ? ar.affected_components.map(c => `<span class="tag-chip">${escHtml(c)}</span>`).join('')
    : `<span style="color:#4A4D5E;">-</span>`;

  const row = (label, value) => `
    <div class="analysis-row">
      <div class="analysis-row-label">${label}</div>
      <div class="analysis-row-value">${value}</div>
    </div>`;

  const val = v => escHtml(v || '') || '<span style="color:#4A4D5E;">-</span>';

  return `<div class="analysis-grid" style="background:#141720;border-radius:8px;padding:4px 16px 12px;">
    <div class="analysis-section-header">기본 정보</div>
    ${row('오류 케이스', val(ar.error_type) + severityBadge)}
    ${row('발생 위치', val(ar.error_location))}
    ${row('추정 발생 시각', val(ar.incident_time))}
    <div class="analysis-section-header">원인 분석</div>
    ${row('장애 원인', val(ar.cause))}
    ${row('원인 근거', val(ar.evidence))}
    <div class="analysis-section-header">조치 및 방지</div>
    ${row('즉시 조치 사항', actionItemsHtml)}
    ${row('영향 범위', val(ar.impact))}
    ${row('영향 컴포넌트', componentsHtml)}
    ${row('재발 방지 권고', val(ar.recommendation))}
  </div>`;
}
