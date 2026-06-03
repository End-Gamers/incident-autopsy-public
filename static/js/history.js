// ══ 오류 이력 탭 ══

let _historyAll = [];
let _historySortAsc = false;
const HISTORY_PAGE_SIZE = 10;
let _historyPage = 1;

/** 장애 분석 이력 목록을 API에서 조회하여 테이블에 렌더링하고 차트를 갱신한다. */
async function loadHistory() {
  const skeletonRows = Array.from({length: 3}, () => `
    <tr class="skeleton-row">
      <td><div class="skeleton-cell w-sm"></div></td>
      <td><div class="skeleton-cell w-lg"></div></td>
      <td><div class="skeleton-cell w-md"></div></td>
      <td><div class="skeleton-cell w-xs"></div></td>
      <td><div class="skeleton-cell w-xs"></div></td>
      <td><div class="skeleton-cell w-xs"></div></td>
    </tr>`).join('');
  document.getElementById('historyBody').innerHTML = skeletonRows;

  const res = await fetch('/api/reports');
  _historyAll = await res.json();
  renderCharts(_historyAll);

  const providers = [...new Set(_historyAll.map(r => r.ai_provider))];
  const sel = document.getElementById('filterProvider');
  const cur = sel.value;
  sel.innerHTML = '<option value="">전체 AI</option>' +
    providers.map(p => `<option value="${p}"${p===cur?' selected':''}>${providerLabel(p)}</option>`).join('');

  updateGlobalKpi(_historyAll);
  _historyPage = 1;
  renderHistoryTable();
}

/** 필터·정렬 적용 후 테이블을 다시 그린다. */
function applyFilter() { _historyPage = 1; renderHistoryTable(); }

/** 날짜 정렬 방향을 토글한다. */
function toggleSort() {
  _historySortAsc = !_historySortAsc;
  const btn = document.getElementById('sortBtn');
  btn.innerHTML = `<svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
    <line x1="1" y1="3" x2="11" y2="3"/><line x1="3" y1="6" x2="9" y2="6"/><line x1="5" y1="9" x2="7" y2="9"/>
  </svg> ${_historySortAsc ? '오래된순' : '최신순'}`;
  renderHistoryTable();
}

/** 필터·정렬·페이지 상태를 반영해 테이블과 페이지네이션을 렌더링한다. */
function renderHistoryTable() {
  const provider = document.getElementById('filterProvider').value;
  const status   = document.getElementById('filterStatus').value;

  let list = _historyAll.filter(r =>
    (!provider || r.ai_provider === provider) &&
    (!status   || r.status === status)
  );
  list.sort((a, b) => {
    const d = new Date(a.created_at) - new Date(b.created_at);
    return _historySortAsc ? d : -d;
  });

  document.getElementById('filterCount').textContent = list.length < _historyAll.length
    ? `${list.length} / ${_historyAll.length}건` : `총 ${list.length}건`;

  const totalPages = Math.max(1, Math.ceil(list.length / HISTORY_PAGE_SIZE));
  if (_historyPage > totalPages) _historyPage = totalPages;

  const tbody = document.getElementById('historyBody');
  if (!list.length) {
    tbody.innerHTML = '<tr><td colspan="9" class="empty-state">분석된 이력이 없습니다.</td></tr>';
    return;
  }

  tbody.innerHTML = list.map(r => {
    const dt = new Date(r.created_at);
    const dateStr = `${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')}<br>${String(dt.getHours()).padStart(2,'0')}:${String(dt.getMinutes()).padStart(2,'0')}`;
    const statusBadge = {
      completed: '<span class="badge badge-completed">완료</span>',
      failed:    '<span class="badge badge-failed">실패</span>',
      analyzing: '<span class="badge badge-analyzing">분석 중</span>',
    }[r.status] || r.status;
    const reportBadge = r.generated_report_count > 0
      ? `<span class="badge badge-report">보고서 ${r.generated_report_count}건</span>` : '';
    const severityBadge = r.severity
      ? `<span class="badge badge-${r.severity.toLowerCase()}">${r.severity}</span>`
      : '<span class="analysis-empty-val" style="font-size:12px;">-</span>';
    const errorType = r.error_type
      ? `<span style="font-size:13px;">${escHtml(r.error_type)}</span>`
      : '<span class="analysis-empty-val" style="font-size:12px;">-</span>';
    const filenameCell = r.has_log_file
      ? `<a href="/api/reports/${r.id}/log/download" class="btn-link" style="font-size:13px;" download="${escHtml(r.log_filename)}">${escHtml(r.log_filename)}</a>`
      : `<span style="font-size:13px;color:#8B8FA8;">${escHtml(r.log_filename)}</span>`;
    return `<tr>
      <td style="color:#8B8FA8;font-size:13px;white-space:nowrap;">${dateStr}</td>
      <td>${errorType}</td>
      <td style="white-space:nowrap;">${severityBadge}</td>
      <td>${filenameCell}</td>
      <td style="white-space:nowrap;">${PROVIDER_LABEL[r.ai_provider] || r.ai_provider}</td>
      <td style="white-space:nowrap;">${statusBadge}</td>
      <td style="white-space:nowrap;">${reportBadge}</td>
      <td style="white-space:nowrap;"><button class="btn-link" onclick="openDetail('${r.id}','${r.status}')">보기</button></td>
      <td style="white-space:nowrap;"><button class="btn-link-danger" onclick="deleteIncident('${r.id}')">삭제</button></td>
    </tr>`;
  }).join('');
}

/** 장애 분석 이력을 삭제하고 목록을 갱신한다.
 * @param {string} incidentId
 */
async function deleteIncident(incidentId) {
  if (!confirm('이 이력을 삭제하면 연관된 생성 보고서도 함께 삭제됩니다.\n계속하시겠습니까?')) return;
  const res = await fetch(`/api/reports/${incidentId}`, { method: 'DELETE' });
  if (res.ok) {
    loadHistory();
  } else {
    const data = await res.json().catch(() => ({}));
    alert(data.detail || '삭제에 실패했습니다.');
  }
}

/** 특정 이력의 상세 정보와 생성된 보고서 목록을 모달로 표시한다.
 * @param {string} incidentId
 * @param {string} status
 */
async function openDetail(incidentId, status) {
  const [res, provRes] = await Promise.all([
    fetch(`/api/reports/${incidentId}`),
    fetch('/api/available-providers'),
  ]);
  const incident = await res.json();
  const _detailProviders = await provRes.json();

  const ar = incident.analysis_result || {};
  const dt = new Date(incident.created_at);
  const dateStr = formatDateTime(dt);
  const statusBadge = renderStatusBadge(status);

  const genReports = incident.generated_reports || [];
  const genListHTML = genReports.length
    ? `<div class="report-list">${genReports.map(g => {
        const gdt = new Date(g.created_at);
        const gdStr = `${formatDate(gdt)} ${String(gdt.getHours()).padStart(2,'0')}:${String(gdt.getMinutes()).padStart(2,'0')}`;
        return `<div class="report-item">
          <span class="report-item-name" onclick="openReportView('${incidentId}','${g.id}','${g.report_type_name}')">${escHtml(g.display_name || g.report_type_name)}</span>
          <div class="report-item-right">
            <span class="report-item-date">${gdStr}</span>
            <button class="btn-link-danger" onclick="confirmDeleteGenReport('${incidentId}','${g.id}','${g.report_type_name}')">삭제</button>
          </div>
        </div>`;
      }).join('')}</div>`
    : '<div class="empty-text">생성된 보고서가 없습니다.</div>';

  const _detailProviderOptions = _detailProviders.map(p =>
    `<option value="${p}">${PROVIDER_LABEL[p] || p}</option>`
  ).join('');

  const generateSection = status === 'completed' ? `
    <hr class="modal-divider">
    <div class="modal-section-title">생성된 보고서</div>
    ${genListHTML}
    <div class="generate-row" id="generateRow-${incidentId}">
      <select id="reportTypeSelect-${incidentId}"><option value="">보고서 타입 선택</option></select>
      <select id="generateAiSelect-${incidentId}"><option value="">AI 선택</option>${_detailProviderOptions}</select>
      <button class="btn-primary" onclick="generateReport('${incidentId}')">생성</button>
    </div>
    <div id="generateError-${incidentId}"></div>` : '';

  const logDownloadBtn = incident.has_log_file
    ? `<a href="/api/reports/${incidentId}/log/download" class="btn-secondary" style="font-size:12px;padding:6px 14px;text-decoration:none;" download="${escHtml(incident.log_filename)}">로그 파일 다운로드</a>`
    : '';

  document.getElementById('detailContent').innerHTML = `
    <div class="modal-meta">발생 시각: ${dateStr}</div>
    <div class="modal-meta" style="display:flex;align-items:center;gap:12px;">
      <span>파일명: ${escHtml(incident.log_filename)}</span>
      ${logDownloadBtn}
    </div>
    <div class="modal-meta">분석 AI: ${PROVIDER_LABEL[incident.ai_provider] || incident.ai_provider}</div>
    <div class="modal-meta">상태: ${statusBadge}</div>
    <hr class="modal-divider">
    <div class="modal-section-title">AI 분석 결과</div>
    <div style="margin-bottom:16px;">${renderAnalysisGrid(ar)}</div>
    ${generateSection}`;

  if (status === 'completed') {
    const typesRes = await fetch('/api/report-types');
    const types = await typesRes.json();
    const sel = document.getElementById(`reportTypeSelect-${incidentId}`);
    types.forEach(t => {
      const opt = document.createElement('option');
      opt.value = t.id;
      opt.textContent = t.name;
      sel.appendChild(opt);
    });
    renderGuideLinkRows(incidentId);
  }

  document.getElementById('detailOverlay').classList.add('open');
}

/** 선택된 보고서 타입으로 보고서 생성 API를 호출한다.
 * @param {string} incidentId
 */
async function generateReport(incidentId) {
  const sel = document.getElementById(`reportTypeSelect-${incidentId}`);
  const aiSel = document.getElementById(`generateAiSelect-${incidentId}`);
  const errEl = document.getElementById(`generateError-${incidentId}`);
  errEl.innerHTML = '';
  if (!sel.value) { errEl.innerHTML = '<div class="error-box" style="margin-top:8px;">보고서 타입을 선택해주세요.</div>'; return; }
  if (!aiSel.value) { errEl.innerHTML = '<div class="error-box" style="margin-top:8px;">AI를 선택해주세요.</div>'; return; }

  const btn = document.querySelector(`#generateRow-${incidentId} .btn-primary`);
  btn.disabled = true;
  btn.textContent = '생성 중...';

  const res = await fetch(`/api/reports/${incidentId}/generated`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ report_type_id: sel.value, ai_provider: aiSel.value }),
  });

  if (res.ok) {
    closeModal('detailOverlay');
    await loadHistory();
    openDetail(incidentId, 'completed');
  } else {
    const data = await res.json();
    errEl.innerHTML = `<div class="error-box" style="margin-top:8px;">${data.detail}</div>`;
    btn.disabled = false;
    btn.textContent = '생성';
  }
}

// ── 보고서 생성 모달 ──
let _reportGenIncidentId = '';
let _reportGenAnalysis = {};

/** 보고서 생성 전용 모달을 연다.
 * @param {string} incidentId
 */
async function openReportGenModal(incidentId) {
  const [incidentRes, typesRes] = await Promise.all([
    fetch(`/api/reports/${incidentId}`),
    fetch('/api/report-types'),
  ]);
  const incident = await incidentRes.json();
  const types = await typesRes.json();

  _reportGenIncidentId = incidentId;
  _reportGenAnalysis = incident.analysis_result || {};

  const genReports = incident.generated_reports || [];
  const genListHTML = genReports.length
    ? `<div class="report-list">${genReports.map(g => {
        const gdt = new Date(g.created_at);
        const gdStr = `${String(gdt.getMonth()+1).padStart(2,'0')}-${String(gdt.getDate()).padStart(2,'0')} ${String(gdt.getHours()).padStart(2,'0')}:${String(gdt.getMinutes()).padStart(2,'0')}`;
        return `<div class="report-item">
          <span class="report-item-name" onclick="openReportView('${incidentId}','${g.id}','${g.report_type_name}')">${escHtml(g.display_name || g.report_type_name)}</span>
          <div class="report-item-right">
            <span class="report-item-date">${gdStr}</span>
            <a href="/api/reports/${incidentId}/generated/${g.id}/download" class="btn-link" style="font-size:12px;" download>다운로드</a>
          </div>
        </div>`;
      }).join('')}</div>`
    : '<div style="color:#8B8FA8;font-size:13px;margin-bottom:8px;">생성된 보고서가 없습니다.</div>';

  const typeOptions = types.map(t => `<option value="${t.id}">${escHtml(t.name)}</option>`).join('');
  const providersRes = await fetch('/api/available-providers');
  const providers = await providersRes.json();
  const providerOptions = providers.map(p =>
    `<option value="${p}">${PROVIDER_LABEL[p] || p}</option>`
  ).join('');

  document.getElementById('reportGenContent').innerHTML = `
    <div class="modal-meta" style="margin-bottom:4px;">파일명: ${escHtml(incident.log_filename)}</div>
    <div class="modal-meta" style="margin-bottom:12px;">분석 AI: ${PROVIDER_LABEL[incident.ai_provider] || incident.ai_provider}</div>
    <hr class="modal-divider">
    <div class="modal-section-title">생성된 보고서</div>
    ${genListHTML}
    <div style="display:flex;flex-direction:column;gap:8px;margin-top:8px;">
      <select id="reportGenTypeSelect" onchange="onReportTypeChange()"><option value="">보고서 타입 선택</option>${typeOptions}</select>
      <select id="reportGenAiSelect"><option value="">보고서 작성 AI 선택</option>${providerOptions}</select>
      <div style="text-align:right;">
        <button class="btn-primary" onclick="submitReportGen('${incidentId}')">생성</button>
      </div>
    </div>
    <div id="reportGenPreview"></div>
    <div id="reportGenError"></div>`;

  document.getElementById('reportGenOverlay').classList.add('open');
}

/** 보고서 타입 선택 시 요구 항목 미리보기를 표시한다. */
async function onReportTypeChange() {
  const typeId = document.getElementById('reportGenTypeSelect').value;
  const previewEl = document.getElementById('reportGenPreview');
  if (!typeId) { previewEl.innerHTML = ''; return; }

  previewEl.innerHTML = '<div style="color:#8B8FA8;font-size:13px;padding:8px 0;">항목을 불러오는 중...</div>';

  const res = await fetch(`/api/report-types/${typeId}`);
  const data = await res.json();
  const requirements = (data.template && data.template.analysis && data.template.analysis.requirements) || [];
  previewEl.innerHTML = renderRequirementsPreview(requirements, _reportGenAnalysis);
}

/** 보고서 타입 요구 항목 미리보기 테이블 HTML을 반환한다.
 * @param {Array} requirements
 * @param {Object} ar
 * @returns {string}
 */
function renderRequirementsPreview(requirements, ar) {
  if (!requirements.length) return '<div style="color:#8B8FA8;font-size:13px;padding:8px 0;">등록된 요구 항목이 없습니다.</div>';

  const rows = requirements.map(req => {
    const value = mapRequirementToAnalysis(req.field, req.description || '', ar);
    const valueHtml = value
      ? `<span style="color:#C4C7D9;white-space:pre-wrap;">${escHtml(value)}</span>`
      : `<span class="analysis-empty-val" style="font-style:italic;">미도출</span>`;
    return `<tr>
      <td style="width:35%;padding:8px 12px;border-top:1px solid var(--border);font-size:13px;color:var(--text-muted);vertical-align:top;">${escHtml(req.field)}</td>
      <td style="padding:8px 12px;border-top:1px solid var(--border);font-size:13px;vertical-align:top;">${valueHtml}</td>
    </tr>`;
  }).join('');

  return `
    <div class="modal-section-title" style="margin-top:14px;">보고서 항목 미리보기</div>
    <div style="font-size:12px;color:#6B7090;margin-bottom:8px;">분석 결과를 바탕으로 채울 수 있는 항목을 표시합니다.</div>
    <table style="width:100%;border-collapse:collapse;background:var(--surface);border-radius:6px;overflow:hidden;border:1px solid var(--border);">
      <thead>
        <tr>
          <th style="padding:8px 12px;background:var(--surface-raised);font-size:11px;font-weight:600;color:var(--text-muted);text-align:left;letter-spacing:.05em;">항목</th>
          <th style="padding:8px 12px;background:var(--surface-raised);font-size:11px;font-weight:600;color:var(--text-muted);text-align:left;letter-spacing:.05em;">분석 결과</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>`;
}

/** 보고서 요구 항목명과 분석 결과를 키워드 매핑으로 연결한다.
 * @param {string} fieldName
 * @param {string} description
 * @param {Object} ar
 * @returns {string}
 */
function mapRequirementToAnalysis(fieldName, description, ar) {
  const text = (fieldName + ' ' + description).toLowerCase();
  if (/원인|cause|발생\s*이유/.test(text)) return ar.cause || '';
  if (/조치|action|대응|처리|해결/.test(text)) {
    const items = ar.action_items;
    return Array.isArray(items) ? items.map((v, i) => `${i+1}. ${v}`).join('\n') : (items || '');
  }
  if (/권고|재발|방지|recommendation|개선/.test(text)) return ar.recommendation || '';
  if (/영향\s*범위|impact|영향도/.test(text)) return ar.impact || '';
  if (/컴포넌트|component|서비스명|시스템/.test(text)) {
    const comps = ar.affected_components;
    return Array.isArray(comps) ? comps.join(', ') : (comps || '');
  }
  if (/근거|evidence|증거|로그|스택|트레이스/.test(text)) return ar.evidence || '';
  if (/위치|location|클래스|메서드|서버|포트/.test(text)) return ar.error_location || '';
  if (/발생\s*시각?|발생\s*시간|time|일시/.test(text)) return ar.incident_time || '';
  if (/오류\s*[케유]이스?|error.type|유형|타입|분류/.test(text)) return ar.error_type || '';
  if (/심각|severity|중요도|등급/.test(text)) return ar.severity || '';
  return '';
}

/** 보고서 생성 모달에서 선택된 타입·AI로 보고서를 생성한다.
 * @param {string} incidentId
 */
async function submitReportGen(incidentId) {
  const typeSel = document.getElementById('reportGenTypeSelect');
  const aiSel = document.getElementById('reportGenAiSelect');
  const errEl = document.getElementById('reportGenError');
  errEl.innerHTML = '';

  if (!typeSel.value) {
    errEl.innerHTML = '<div class="error-box" style="margin-top:8px;">보고서 타입을 선택해주세요.</div>';
    return;
  }
  if (!aiSel.value) {
    errEl.innerHTML = '<div class="error-box" style="margin-top:8px;">보고서 작성 AI를 선택해주세요.</div>';
    return;
  }

  const btn = document.querySelector('#reportGenContent .btn-primary');
  const origText = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'AI 보고서 작성 중...';

  const res = await fetch(`/api/reports/${incidentId}/generated`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ report_type_id: typeSel.value, ai_provider: aiSel.value }),
  });

  btn.disabled = false;
  btn.textContent = origText;

  if (res.ok) {
    const created = await res.json();
    await loadHistory();
    await openReportGenModal(incidentId);
    errEl.innerHTML = `<div style="margin-top:8px;padding:8px 12px;background:#14301F;border-radius:6px;font-size:13px;color:#22C55E;">
      보고서가 생성되었습니다.
      <a href="/api/reports/${incidentId}/generated/${created.id}/download"
         style="color:#4F8EF7;margin-left:8px;text-decoration:none;font-weight:600;"
         download>다운로드 ↓</a>
    </div>`;
  } else {
    const data = await res.json();
    errEl.innerHTML = `<div class="error-box" style="margin-top:8px;">${data.detail}</div>`;
  }
}

/** 생성된 보고서의 전문을 뷰어 모달로 표시한다.
 * @param {string} incidentId
 * @param {string} genId
 * @param {string} typeName
 */
async function openReportView(incidentId, genId, typeName) {
  const res = await fetch(`/api/reports/${incidentId}/generated/${genId}`);
  if (!res.ok) return;
  const data = await res.json();
  document.getElementById('reportViewTitle').textContent = typeName;
  const contentEl = document.getElementById('reportViewContent');
  contentEl.textContent = data.content;
  const dlBtn = document.getElementById('reportViewDownloadBtn');
  dlBtn.onclick = () => { window.location.href = `/api/reports/${incidentId}/generated/${genId}/download`; };
  document.getElementById('reportViewOverlay').classList.add('open');
  requestAnimationFrame(() => { contentEl.scrollTop = 0; });
}

/** 텍스트 내용을 파일로 다운로드한다.
 * @param {string} content
 * @param {string} filename
 */
function downloadText(content, filename) {
  const blob = new Blob([content], { type: 'text/plain; charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}

/** 생성된 보고서 삭제 확인 다이얼로그를 표시한다.
 * @param {string} incidentId
 * @param {string} genId
 * @param {string} typeName
 */
function confirmDeleteGenReport(incidentId, genId, typeName) {
  document.getElementById('deleteConfirmMsg').textContent = `"${typeName}"을 삭제할까요?`;
  document.getElementById('deleteConfirmBtn').onclick = async () => {
    await fetch(`/api/reports/${incidentId}/generated/${genId}`, { method: 'DELETE' });
    closeModal('deleteConfirmOverlay');
    closeModal('detailOverlay');
    await loadHistory();
    openDetail(incidentId, 'completed');
  };
  document.getElementById('deleteConfirmOverlay').classList.add('open');
}
