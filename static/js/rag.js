// ══ 조치 이력 관리 탭 (RAG) ══

const _guideLinks = {};
let _ragAll = [];

/** ChromaDB 인덱스 통계와 목록을 로드한다. */
async function loadRagIncidents() {
  const [statsRes, listRes] = await Promise.all([
    fetch('/api/v2/rag/stats'),
    fetch('/api/v2/rag/incidents'),
  ]);
  const stats = await statsRes.json();
  const list  = await listRes.json();
  _ragAll = list;
  const modelStatus = stats.model_available ? '모델 활성' : '모델 비활성';
  document.getElementById('ragStatsText').textContent =
    `총 ${stats.total}개 인덱싱됨  ·  ${modelStatus}`;
  filterRagList();
}

/** 검색어로 RAG 목록을 클라이언트 사이드 필터링한다. */
function filterRagList() {
  const q = (document.getElementById('ragSearchInput')?.value || '').toLowerCase();
  const filtered = q
    ? _ragAll.filter(m =>
        (m.title      || '').toLowerCase().includes(q) ||
        (m.cause      || '').toLowerCase().includes(q) ||
        (m.resolution || '').toLowerCase().includes(q))
    : _ragAll;

  document.getElementById('ragCount').textContent = `${filtered.length}건`;
  document.getElementById('ragList').innerHTML = filtered.length
    ? filtered.map(renderRagCard).join('')
    : '<div class="empty-state"><span class="empty-icon">🗂️</span>조치 이력이 없습니다.<br><span style="font-size:12px;color:var(--text-subtle);">오류 이력에서 분석 결과를 승인하면 여기에 축적됩니다.</span></div>';
}

/** 참고문서 배열 또는 JSON 문자열을 링크 HTML로 변환한다.
 * @param {Array|string|null} raw
 * @returns {string}
 */
function renderGuideLinksHtml(raw) {
  let links = [];
  if (!raw) return '';
  if (Array.isArray(raw)) {
    links = raw;
  } else {
    try {
      const p = JSON.parse(raw);
      links = Array.isArray(p) ? p : [];
    } catch { links = raw ? [{name: '', url: raw}] : []; }
  }
  const filtered = links.filter(l => l.url);
  if (!filtered.length) return '';
  return filtered.map(l =>
    `<a href="${escHtml(l.url)}" target="_blank" class="guide-link">📄 ${escHtml(l.name || l.url)}</a>`
  ).join(' ');
}

/** RAG 인시던트 하나를 관리 카드 HTML로 렌더링한다.
 * @param {Object} m
 * @returns {string}
 */
function renderRagCard(m) {
  const sevClass = (m.severity || '').toLowerCase();
  const comps = (m.affected_components || [])
    .map(c => `<span class="component-chip">${escHtml(c)}</span>`).join('');
  const date = m.created_at ? m.created_at.split('T')[0] : '';
  const safeTitle = escHtml(m.title).replace(/'/g, '&#39;');
  return `<div class="rag-mgmt-card">
    <div class="rag-mgmt-header">
      <span class="badge badge-${sevClass}">${escHtml(m.severity)}</span>
      <span class="rag-mgmt-title">${escHtml(m.title)}</span>
      <span class="rag-mgmt-date">${date}</span>
      <button class="btn-link-danger" onclick="confirmDeleteResolution('${m.incident_id}','${safeTitle}')">삭제</button>
    </div>
    <div class="rag-mgmt-row">
      <span class="rag-mgmt-label">원인</span><span>${escHtml(m.cause)}</span>
    </div>
    ${comps ? `<div class="rag-mgmt-row"><span class="rag-mgmt-label">컴포넌트</span><div class="component-chips">${comps}</div></div>` : ''}
    <div class="rag-mgmt-row">
      ${m.resolver_role ? `<span class="resolver-role-badge">${escHtml(m.resolver_role)}</span>` : ''}
      ${m.resolved_at   ? `<span class="rag-mgmt-date" style="margin-left:4px">📅 ${m.resolved_at}</span>` : ''}
    </div>
    <div class="rag-mgmt-row"><span class="rag-mgmt-label">조치 내용</span><span class="rag-mgmt-resolution">${escHtml(m.resolution)}</span></div>
    ${(() => { const h = renderGuideLinksHtml(m.guide_url); return h ? `<div class="rag-mgmt-row"><span class="rag-mgmt-label">참고문서</span><div style="display:flex;gap:6px;flex-wrap:wrap">${h}</div></div>` : ''; })()}
  </div>`;
}

/** 조치 이력 삭제 확인 다이얼로그를 표시한다.
 * @param {string} incidentId
 * @param {string} title
 */
function confirmDeleteResolution(incidentId, title) {
  document.getElementById('deleteConfirmMsg').textContent =
    `"${title}" 의 조치 이력을 삭제하시겠습니까? RAG 검색에서 제외됩니다.`;
  const btn = document.getElementById('deleteConfirmBtn');
  btn.onclick = async () => {
    closeModal('deleteConfirmOverlay');
    const res = await fetch(`/api/v2/incidents/${incidentId}/resolution`, { method: 'DELETE' });
    if (res.ok) { showToast('조치 이력이 삭제되었습니다.'); await loadRagIncidents(); }
    else { showToast('삭제에 실패했습니다.', 'error'); }
  };
  document.getElementById('deleteConfirmOverlay').classList.add('open');
}

/** 유사 과거 조치 이력 리스트를 카드 HTML로 렌더링한다.
 * @param {Array|null} pastIncidents
 * @returns {string}
 */
function renderPastIncidents(pastIncidents) {
  if (!pastIncidents || !pastIncidents.length) return '';
  const items = pastIncidents.map(p => {
    const sevClass = (p.severity || '').toLowerCase();
    const comps = (p.affected_components || [])
      .map(c => `<span class="component-chip">${escHtml(c)}</span>`).join('');
    return `<div class="past-incident-card">
      <div class="past-incident-header">
        <span class="badge badge-${sevClass}">${escHtml(p.severity)}</span>
        <span class="past-incident-title">${escHtml(p.title)}</span>
        <span class="past-incident-sim">${p.similarity_pct}% 유사</span>
        ${p.resolver_role ? `<span class="resolver-role-badge">${escHtml(p.resolver_role)}</span>` : ''}
        ${p.resolved_at   ? `<span class="past-incident-date-tag">${p.resolved_at}</span>`           : ''}
      </div>
      <div class="past-incident-row"><span class="past-incident-label">원인</span><span>${escHtml(p.cause)}</span></div>
      ${comps ? `<div class="past-incident-row"><span class="past-incident-label">컴포넌트</span><div class="component-chips">${comps}</div></div>` : ''}
      <div class="past-incident-row"><span class="past-incident-label">실제 조치</span><span class="past-incident-resolution">${escHtml(p.resolution)}</span></div>
      ${(() => { const h = renderGuideLinksHtml(p.guide_links || p.guide_url); return h ? `<div class="past-incident-row"><span class="past-incident-label">참고문서</span><div style="display:flex;gap:6px;flex-wrap:wrap">${h}</div></div>` : ''; })()}
    </div>`;
  }).join('');
  return `<div class="past-incidents-section">
    <div class="past-incidents-title">🔍 과거 유사 장애 조치 이력</div>
    ${items}
  </div>`;
}

/** 참고문서 링크 행을 DOM에 렌더링한다.
 * @param {string} incidentId
 */
function renderGuideLinkRows(incidentId) {
  const container = document.getElementById(`guideLinksContainer-${incidentId}`);
  if (!container) return;
  const links = _guideLinks[incidentId] || [];
  container.innerHTML = links.map((l, idx) => `
    <div class="guide-link-row" id="guide-row-${incidentId}-${idx}">
      <input type="text" placeholder="문서명" class="resolution-input guide-name"
        value="${(l.name||'').replace(/"/g,'&quot;')}"
        oninput="_guideLinks['${incidentId}'][${idx}].name=this.value">
      <input type="text" placeholder="링크 (https://... 또는 /내부경로)"
        class="resolution-input guide-url-input"
        value="${(l.url||'').replace(/"/g,'&quot;')}"
        oninput="_guideLinks['${incidentId}'][${idx}].url=this.value">
      <button type="button" class="btn-link-danger" onclick="removeGuideLink('${incidentId}',${idx})">삭제</button>
    </div>`).join('');
}

/** 참고문서 행을 추가한다.
 * @param {string} incidentId
 */
function addGuideLink(incidentId) {
  if (!_guideLinks[incidentId]) _guideLinks[incidentId] = [];
  _guideLinks[incidentId].push({name: '', url: ''});
  renderGuideLinkRows(incidentId);
}

/** 참고문서 행을 제거한다.
 * @param {string} incidentId
 * @param {number} idx
 */
function removeGuideLink(incidentId, idx) {
  _guideLinks[incidentId]?.splice(idx, 1);
  renderGuideLinkRows(incidentId);
}

/** 운영자 조치 결과를 저장하고 벡터 DB에 인덱싱한다.
 * @param {string} incidentId
 */
async function saveResolution(incidentId) {
  const text  = (document.getElementById(`resolutionInput-${incidentId}`)?.value || '').trim();
  const role  = document.getElementById(`resolverRole-${incidentId}`)?.value || null;
  const links = (_guideLinks[incidentId] || [])
    .filter(l => (l.url || '').trim())
    .map(l => ({ name: (l.name || '').trim(), url: (l.url || '').trim() }));
  if (!text) { showToast('조치 내용을 입력하세요.', 'error'); return; }

  const res = await fetch(`/api/v2/incidents/${incidentId}/resolution`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ resolution: text, resolver_role: role, guide_links: links.length ? links : null }),
  });

  if (res.ok) {
    const saved = await res.json();
    showToast('조치 결과가 저장되었습니다.');
    const section = document.getElementById(`resolutionSection-${incidentId}`);
    const btn = section?.querySelector('.btn-primary');
    if (btn) btn.textContent = '수정';
    const existingBadge = section?.querySelector('.badge-valid');
    if (!existingBadge) {
      section?.querySelector('.resolution-actions')
        ?.insertAdjacentHTML('beforeend',
          `<span class="badge badge-valid">저장됨</span>
           <span class="resolution-reg-date">📅 ${saved.resolved_at || ''}</span>`);
    }
  } else {
    const err = await res.json().catch(() => ({}));
    showToast(err.detail || '저장에 실패했습니다.', 'error');
  }
}
