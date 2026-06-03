// ══ 관리: 보고서 타입 ══

let selectedTypeFile = null;
let currentTypeId = null;

/** 보고서 타입 등록 모달 관련 이벤트 리스너를 초기화한다. 모달 주입 후 호출해야 한다. */
function initReportTypes() {
  const typeUploadArea = document.getElementById('typeUploadArea');
  const typeFileInput  = document.getElementById('typeFileInput');

  typeUploadArea.addEventListener('click', () => typeFileInput.click());
  typeUploadArea.addEventListener('dragover', e => { e.preventDefault(); typeUploadArea.classList.add('drag-over'); });
  typeUploadArea.addEventListener('dragleave', () => typeUploadArea.classList.remove('drag-over'));
  typeUploadArea.addEventListener('drop', e => {
    e.preventDefault(); typeUploadArea.classList.remove('drag-over');
    if (e.dataTransfer.files[0]) handleTypeFile(e.dataTransfer.files[0]);
  });
  typeFileInput.addEventListener('change', () => { if (typeFileInput.files[0]) handleTypeFile(typeFileInput.files[0]); });
  document.getElementById('typeAiSelect').addEventListener('change', checkRegisterTypeReady);
}

/** 등록된 보고서 타입 목록을 API에서 조회하여 테이블에 렌더링한다. */
async function loadReportTypes() {
  const res = await fetch('/api/report-types');
  const types = await res.json();
  const tbody = document.getElementById('reportTypeBody');
  if (!types.length) {
    tbody.innerHTML = '<tr><td colspan="3" class="empty-state">등록된 보고서 타입이 없습니다.</td></tr>';
    return;
  }
  tbody.innerHTML = types.map(t => {
    const dt = new Date(t.created_at);
    const ds = formatDate(dt);
    return `<tr>
      <td><span class="btn-link" onclick="openTypeDetail('${t.id}')">${t.name}</span></td>
      <td style="color:#8B8FA8;font-size:13px;">${ds}</td>
      <td style="text-align:right;">
        <button class="btn-link-danger" onclick="confirmDeleteType('${t.id}','${t.name}')">삭제</button>
      </td>
    </tr>`;
  }).join('');
}

/** 보고서 타입 상세 모달을 열고 데이터를 렌더링한다.
 * @param {string} typeId
 */
async function openTypeDetail(typeId) {
  currentTypeId = typeId;
  const [res, providersRes] = await Promise.all([
    fetch(`/api/report-types/${typeId}`),
    fetch('/api/available-providers'),
  ]);
  const data = await res.json();
  const providers = await providersRes.json();

  const nameInput = document.getElementById('typeDetailNameInput');
  nameInput.value = data.name;
  nameInput.onfocus = () => { nameInput.style.borderBottomColor = '#5B7EF5'; };
  nameInput.onblur = () => {
    nameInput.style.borderBottomColor = 'transparent';
    saveReportTypeName(typeId, nameInput.value);
  };
  nameInput.onkeydown = e => { if (e.key === 'Enter') nameInput.blur(); };

  const tmplSpan = document.getElementById('typeDetailTemplateLink');
  if (data.template) {
    tmplSpan.innerHTML = `<a href="/api/report-types/${typeId}/template/download"
      download="${data.template.filename}"
      style="color:#8B8FA8;font-size:13px;text-decoration:none;" title="형식 파일 다운로드">
      📄 ${data.template.filename}
    </a>`;
  } else {
    tmplSpan.innerHTML = '';
  }

  renderTemplateAnalysis(data.template);
  renderSynthesis(data.synthesis_latest, data.synthesis_history || []);
  renderCompletedReports(data.completed_reports || [], typeId, providers);

  document.getElementById('typeDetailOverlay').classList.add('open');
}

/** 보고서 형식 파일 분석 내용을 렌더링한다.
 * @param {Object|null} template
 */
function renderTemplateAnalysis(template) {
  const body = document.getElementById('templateAnalysisBody');
  if (!template || !template.analysis) {
    body.innerHTML = '<p style="color:#8B8FA8;font-size:13px;">형식 파일 분석 정보가 없습니다.</p>';
    return;
  }
  const a = template.analysis;
  const reqs = (a.requirements || []).map(r =>
    `<tr><td style="font-weight:500;">${r.field}</td><td style="color:#C4C7D9;">${r.description || ''}</td></tr>`
  ).join('');
  body.innerHTML = `
    <div class="analysis-label">목적</div>
    <div class="analysis-value">${a.purpose || '-'}</div>
    <div class="analysis-label" style="margin-top:12px;">요구사항 항목</div>
    <div class="table-wrap" style="margin-top:6px;">
      <table>
        <thead><tr><th>항목</th><th>설명</th></tr></thead>
        <tbody>${reqs || '<tr><td colspan="2" class="empty-state">항목 없음</td></tr>'}</tbody>
      </table>
    </div>
    ${a.notes ? `<div class="analysis-label" style="margin-top:12px;">추가 분석</div><div class="analysis-value">${a.notes}</div>` : ''}
  `;
}

/** AI가 반환한 종합 분석 필드를 읽기 좋은 HTML로 변환한다.
 * @param {string|Object|Array} val
 * @returns {string}
 */
function renderSynthesisField(val) {
  if (!val) return '';
  if (typeof val === 'string') return escHtml(val).replace(/\n/g, '<br>');
  if (Array.isArray(val)) {
    if (val.length && typeof val[0] === 'string') return val.map(s => escHtml(s)).join('<br>');
    return val.map(item => {
      if (typeof item === 'string') return escHtml(item);
      return Object.entries(item).map(([k, v]) => `<strong>${escHtml(k)}:</strong> ${escHtml(String(v))}`).join(' / ');
    }).join('<br>');
  }
  return Object.entries(val).map(([k, v]) => {
    if (Array.isArray(v)) {
      const items = v.map(i => typeof i === 'string' ? escHtml(i) : escHtml(JSON.stringify(i))).join(', ');
      return `<strong>${escHtml(k)}:</strong> ${items}`;
    }
    return `<strong>${escHtml(k)}:</strong> ${escHtml(String(v))}`;
  }).join('<br>');
}

/** 종합 분석 내용과 히스토리를 렌더링한다.
 * @param {Object|null} latest
 * @param {Array} history
 */
function renderSynthesis(latest, history) {
  const updatedEl = document.getElementById('synthesisUpdatedAt');
  const body = document.getElementById('synthesisBody');

  if (!latest) {
    updatedEl.textContent = '';
    body.innerHTML = `<p style="color:#8B8FA8;font-size:13px;">완료 보고서의 종합 분석 반영 후 내용이 표시됩니다.</p>`;
    return;
  }

  if (history.length > 0) {
    const dt = new Date(history[0].created_at);
    updatedEl.textContent = `최종 갱신: ${dt.getFullYear()}-${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')} ${String(dt.getHours()).padStart(2,'0')}:${String(dt.getMinutes()).padStart(2,'0')}`;
  }

  const chips = (latest.key_requirements || []).map(k => {
    const label = (typeof k === 'object' && k !== null) ? (k.field || '') : String(k);
    const desc = (typeof k === 'object' && k !== null) ? (k.description || '') : '';
    return `<span class="tag-chip" title="${desc}">${label}</span>`;
  }).join('');

  let histHtml = '';
  if (history.length > 1) {
    histHtml = '<div style="margin-top:16px;border-top:1px solid #2E3138;padding-top:12px;"><div style="font-size:12px;color:#8B8FA8;margin-bottom:8px;">히스토리</div>';
    history.slice(1).forEach(h => {
      const dt = new Date(h.created_at);
      const ds = `${dt.getFullYear()}-${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')} ${String(dt.getHours()).padStart(2,'0')}:${String(dt.getMinutes()).padStart(2,'0')}`;
      histHtml += `<div class="synthesis-history-item collapsible-section" style="margin-bottom:8px;">
        <button class="collapsible-toggle" style="font-size:13px;" onclick="this.nextElementSibling.style.display=this.nextElementSibling.style.display==='none'?'block':'none'">
          <span>▶</span> ${ds}
        </button>
        <div class="collapsible-body" style="display:none;">
          <div class="analysis-label">요약</div><div class="analysis-value">${h.content.summary||''}</div>
          <div class="analysis-label" style="margin-top:8px;">AI 지침</div><div class="analysis-value">${renderSynthesisField(h.content.ai_guidance)}</div>
        </div>
      </div>`;
    });
    histHtml += '</div>';
  }

  body.innerHTML = `
    <div class="analysis-label">요약</div>
    <div class="analysis-value">${latest.summary || ''}</div>
    <div class="analysis-label" style="margin-top:12px;">공통 장애 패턴</div>
    <div class="analysis-value">${renderSynthesisField(latest.common_patterns) || '-'}</div>
    <div class="analysis-label" style="margin-top:12px;">핵심 요구사항</div>
    <div style="margin-top:4px;">${chips || '<span style="color:#8B8FA8;font-size:13px;">없음</span>'}</div>
    <div class="analysis-label" style="margin-top:12px;">AI 보고서 생성 지침</div>
    <div class="analysis-value">${renderSynthesisField(latest.ai_guidance)}</div>
    ${histHtml}
  `;
}

/** 완료 보고서 목록을 카드 형식으로 렌더링한다.
 * @param {Array} reports
 * @param {string} typeId
 * @param {Array} providers
 */
function renderCompletedReports(reports, typeId, providers) {
  const container = document.getElementById('completedReportList');
  const countEl = document.getElementById('completedReportCount');
  countEl.textContent = `(${reports.length}개)`;

  if (!reports.length) {
    container.innerHTML = '<p style="color:#8B8FA8;font-size:13px;">등록된 완료 보고서가 없습니다.</p>';
    return;
  }

  const sorted = [...reports].sort((a, b) => new Date(a.uploaded_at) - new Date(b.uploaded_at));
  const validOrdered = sorted.filter(r => !r.is_mismatched);
  const canSynthesize = {};
  let prevAllSynthesized = true;
  for (const r of validOrdered) {
    canSynthesize[r.id] = prevAllSynthesized;
    if (!r.is_synthesized) prevAllSynthesized = false;
  }

  container.innerHTML = reports.map(r => {
    const dt = new Date(r.uploaded_at);
    const ds = `${dt.getFullYear()}-${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')} ${String(dt.getHours()).padStart(2,'0')}:${String(dt.getMinutes()).padStart(2,'0')}`;
    const a = r.analysis || {};
    const nameStyle = r.is_mismatched ? 'class="mismatch-filename"' : '';
    const mismatchBadge = r.is_mismatched ? `<span class="mismatch-badge">타입 불일치</span>` : '';

    const reqsFilled = (a.requirements_filled || []).map(f =>
      `<tr><td style="font-weight:500;">${escHtml(f.field)}</td><td style="color:#C4C7D9;">${escHtml(f.value||'미입력')}</td></tr>`
    ).join('');

    const addedFields = (a.added_fields || []).map(f =>
      `<tr><td style="font-weight:500;color:#4F8EF7;">${escHtml(f.field)}</td><td style="color:#C4C7D9;">${escHtml(f.reason||'')}</td></tr>`
    ).join('');

    const removedFields = (a.removed_fields || []).map(f =>
      `<tr><td style="font-weight:500;color:#F97316;">${escHtml(f.field)}</td><td style="color:#C4C7D9;">${escHtml(f.reason||'')}</td></tr>`
    ).join('');

    const futureReqs = (a.future_requirements || []).map(f =>
      `<tr><td style="font-weight:500;">${escHtml(f.field)}</td><td style="color:#C4C7D9;">${escHtml(f.description||'')}</td></tr>`
    ).join('');

    const mismatchNote = r.is_mismatched
      ? `<div style="background:#2D1B1B;border:1px solid #F56565;border-radius:6px;padding:10px 12px;margin-bottom:10px;">
          <span style="color:#F56565;font-size:13px;">⚠ 해당 보고서 타입이 아닌 것으로 추론됩니다.</span>
          ${a.mismatch_reason ? `<div style="color:#F56565;font-size:12px;margin-top:4px;">${escHtml(a.mismatch_reason)}</div>` : ''}
        </div>` : '';

    const fieldDiffSection = (addedFields || removedFields) ? `
      <div class="analysis-label" style="margin-top:12px;">항목 변경 내역</div>
      <div class="table-wrap" style="margin-top:6px;margin-bottom:12px;">
        <table><thead><tr><th>항목</th><th>추론 이유</th></tr></thead>
        <tbody>
          ${addedFields ? `<tr><td colspan="2" style="color:#4F8EF7;font-size:11px;padding:4px 8px;background:#1A1D2E;">▲ 추가된 항목</td></tr>${addedFields}` : ''}
          ${removedFields ? `<tr><td colspan="2" style="color:#F97316;font-size:11px;padding:4px 8px;background:#1A1D2E;">▼ 삭제된 항목</td></tr>${removedFields}` : ''}
        </tbody></table>
      </div>` : '';

    const futureReqSection = futureReqs ? `
      <div class="analysis-label" style="margin-top:12px;">추후 보고서 작성 요구사항</div>
      <div class="table-wrap" style="margin-top:6px;margin-bottom:12px;">
        <table><thead><tr><th>항목</th><th>작성 기준</th></tr></thead>
        <tbody>${futureReqs}</tbody></table>
      </div>` : '';

    return `<div class="completed-card">
      <div class="completed-card-header" onclick="toggleCard(this)">
        <span>▶</span>
        <a href="/api/completed-reports/${r.id}/download" download="${r.filename}"
           ${nameStyle} style="font-size:14px;text-decoration:none;color:#22C55E;" onclick="event.stopPropagation()">
          📄 ${escHtml(r.filename)}
        </a>
        ${r.is_synthesized ? `<span style="font-size:11px;font-weight:600;color:#22C55E;background:#14301F;border-radius:4px;padding:2px 7px;margin-left:6px;">종합 분석 완료</span>` : ''}
        ${mismatchBadge}
        <span style="flex:1;"></span>
        <span style="font-size:12px;color:#8B8FA8;">${ds}</span>
      </div>
      <div class="completed-card-body">
        ${mismatchNote}
        ${reqsFilled ? `<div class="analysis-label">요구사항 채움</div>
        <div class="table-wrap" style="margin-top:6px;margin-bottom:12px;">
          <table><thead><tr><th>항목</th><th>내용</th></tr></thead>
          <tbody>${reqsFilled}</tbody></table>
        </div>` : ''}
        ${fieldDiffSection}
        ${futureReqSection}
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:10px;">
          <div><div class="analysis-label">오류 유형</div><div class="analysis-value">${escHtml(a.error_type||'-')}</div></div>
          <div><div class="analysis-label">해결 방안</div><div class="analysis-value">${escHtml(a.solution||'-')}</div></div>
        </div>
        <div class="analysis-label">AI 참고 내용</div>
        <div class="analysis-value">${escHtml(a.ai_reference||'-')}</div>
        ${!r.is_mismatched ? (() => {
          if (r.is_synthesized) {
            return `<div style="margin-top:12px;padding-top:10px;border-top:1px solid #2E3138;">
              <span style="font-size:12px;color:#22C55E;">✓ 종합 분석 반영됨</span>
            </div>`;
          }
          const enabled = canSynthesize[r.id];
          const disabledAttr = enabled ? '' : 'disabled';
          const titleAttr = enabled ? '' : `title="이전 완료 보고서의 종합 분석이 먼저 반영되어야 합니다"`;
          const provOpts = (providers || []).map(p =>
            `<option value="${p}">${PROVIDER_LABEL[p] || p}</option>`
          ).join('');
          return `<div style="margin-top:12px;padding-top:10px;border-top:1px solid #2E3138;display:flex;align-items:center;gap:8px;">
            <select id="synthAi_${r.id}" ${disabledAttr}
              style="flex:1;padding:6px 10px;background:#1A1D23;border:1px solid #2E3138;border-radius:6px;color:#E2E4EF;font-size:13px;${enabled ? '' : 'opacity:0.45;cursor:not-allowed;'}">
              <option value="">AI 선택</option>${provOpts}
            </select>
            <button class="btn-primary" ${disabledAttr} ${titleAttr}
              style="white-space:nowrap;font-size:13px;padding:6px 14px;${enabled ? '' : 'opacity:0.45;cursor:not-allowed;'}"
              onclick="synthesizeCompletedReport('${r.id}', this)">종합 분석 반영</button>
          </div>`;
        })() : ''}
      </div>
    </div>`;
  }).join('');
}

/** 완료 보고서 1건을 종합 분석에 반영하고 결과를 갱신한다.
 * @param {string} reportId
 */
async function synthesizeCompletedReport(reportId, btn) {
  const aiSel = document.getElementById(`synthAi_${reportId}`);
  const aiProvider = aiSel ? aiSel.value : '';
  if (!aiProvider) { alert('AI를 선택해주세요.'); return; }
  const origText = btn.textContent;
  btn.disabled = true;
  btn.textContent = '분석 중...';
  try {
    const res = await fetch(`/api/completed-reports/${reportId}/synthesize`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ai_provider: aiProvider }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(`종합 분석 반영 실패\n\n${data.detail || '알 수 없는 오류가 발생했습니다.'}`);
      btn.disabled = false;
      btn.textContent = origText;
      return;
    }
    openTypeDetail(currentTypeId);
  } catch (e) {
    alert('종합 분석 반영 중 네트워크 오류가 발생했습니다.');
    btn.disabled = false;
    btn.textContent = origText;
  }
}

/** 완료 보고서 카드 접기/펼치기를 토글한다.
 * @param {HTMLElement} header
 */
function toggleCard(header) {
  const body = header.nextElementSibling;
  const arrow = header.querySelector('span');
  const isOpen = body.style.display !== 'none';
  body.style.display = isOpen ? 'none' : 'block';
  arrow.textContent = isOpen ? '▶' : '▼';
}

/** 접기/펼치기 섹션을 토글한다.
 * @param {string} sectionId
 */
function toggleSection(sectionId) {
  const section = document.getElementById(sectionId);
  const btn = section.querySelector('.collapsible-toggle');
  const body = section.querySelector('.collapsible-body');
  const arrow = btn.querySelector('span');
  const isOpen = body.style.display !== 'none';
  body.style.display = isOpen ? 'none' : 'block';
  arrow.textContent = isOpen ? '▶' : '▼';
  btn.classList.toggle('open', !isOpen);
}

/** 보고서 타입명 변경을 서버에 저장한다.
 * @param {string} typeId
 * @param {string} name
 */
async function saveReportTypeName(typeId, name) {
  const trimmed = name.trim();
  if (!trimmed) return;
  const res = await fetch(`/api/report-types/${typeId}/name`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: trimmed }),
  });
  if (res.ok) loadReportTypes();
}

/** 보고서 타입 삭제 확인 다이얼로그를 표시한다.
 * @param {string} typeId
 * @param {string} name
 */
function confirmDeleteType(typeId, name) {
  document.getElementById('deleteConfirmMsg').textContent = `"${name}"을 삭제할까요?`;
  document.getElementById('deleteConfirmBtn').onclick = async () => {
    await fetch(`/api/report-types/${typeId}`, { method: 'DELETE' });
    closeModal('deleteConfirmOverlay');
    loadReportTypes();
  };
  document.getElementById('deleteConfirmOverlay').classList.add('open');
}

/** 등록 모달에서 선택된 파일을 변수에 저장하고 업로드 영역 UI를 갱신한다.
 * @param {File} file
 */
function handleTypeFile(file) {
  selectedTypeFile = file;
  const typeUploadArea = document.getElementById('typeUploadArea');
  typeUploadArea.classList.add('has-file');
  document.getElementById('typeUploadText').innerHTML = `<div class="file-selected">✓ ${file.name}</div>`;
  const nameInput = document.getElementById('typeNameInput');
  if (!nameInput.value.trim()) {
    nameInput.value = file.name.replace(/\.[^/.]+$/, '');
  }
  checkRegisterTypeReady();
}

/** 파일·타입명·AI가 모두 입력됐을 때 등록 버튼을 활성화한다. */
function checkRegisterTypeReady() {
  const typeFileInput = document.getElementById('typeFileInput');
  const hasFile = !!(selectedTypeFile || typeFileInput?.files[0]);
  const hasAi = !!document.getElementById('typeAiSelect')?.value;
  const hasName = !!document.getElementById('typeNameInput')?.value.trim();
  const btn = document.getElementById('registerTypeBtn');
  if (btn) btn.disabled = !(hasFile && hasAi && hasName);
}

/** 보고서 타입 등록 모달을 초기 상태로 리셋하고 AI 목록을 채운 뒤 표시한다. */
async function openRegisterTypeModal() {
  selectedTypeFile = null;
  const typeUploadArea = document.getElementById('typeUploadArea');
  const typeFileInput  = document.getElementById('typeFileInput');
  typeUploadArea.classList.remove('has-file');
  document.getElementById('typeUploadText').innerHTML = '빈 양식 파일을 드래그하거나 클릭하여 선택하세요';
  document.getElementById('registerTypeBtn').disabled = true;
  document.getElementById('registerTypeError').innerHTML = '';
  document.getElementById('typeNameInput').value = '';
  document.getElementById('typeNameError').textContent = '';
  typeFileInput.value = '';

  // ai-provider-select 클래스로 자동 갱신됨 — 명시적 호출로 최신 상태 보장
  await loadAllAiSelects();

  document.getElementById('registerTypeOverlay').classList.add('open');
}

/** 선택된 보고서 양식 파일을 AI 분석 후 서버에 업로드하여 보고서 타입으로 등록한다. */
async function submitReportType() {
  const typeFileInput = document.getElementById('typeFileInput');
  const file = selectedTypeFile || typeFileInput.files[0];
  const name = document.getElementById('typeNameInput').value.trim();
  const aiProvider = document.getElementById('typeAiSelect').value;
  const errEl = document.getElementById('registerTypeError');

  if (!name) { document.getElementById('typeNameError').textContent = '타입명을 입력해주세요.'; return; }
  if (!aiProvider) { errEl.innerHTML = `<div class="error-box" style="margin-bottom:12px;">AI를 선택해주세요.</div>`; return; }
  if (!file) return;

  const btn = document.getElementById('registerTypeBtn');
  btn.disabled = true;
  btn.textContent = '분석 중...';
  errEl.innerHTML = '';

  const formData = new FormData();
  formData.append('name', name);
  formData.append('file', file);
  formData.append('ai_provider', aiProvider);

  try {
    const res = await fetch('/api/report-types', { method: 'POST', body: formData });
    if (res.ok) {
      const data = await res.json();
      closeModal('registerTypeOverlay');
      loadReportTypes();
      if (data.warning) {
        errEl.innerHTML = `<div style="margin-top:8px;padding:8px 12px;background:#27230D;border:1px solid #5C4A00;border-radius:6px;color:#EAB308;font-size:13px;">⚠ ${data.warning}</div>`;
        document.getElementById('registerTypeOverlay').classList.add('open');
      }
    } else {
      const data = await res.json();
      if (data.detail && data.detail.includes('타입명')) {
        document.getElementById('typeNameInput').style.borderColor = '#F56565';
        document.getElementById('typeNameError').textContent = data.detail;
      } else {
        errEl.innerHTML = `<div class="error-box" style="margin-bottom:12px;">${data.detail}</div>`;
      }
      btn.disabled = false;
      btn.textContent = '등록';
    }
  } catch (e) {
    errEl.innerHTML = `<div class="error-box" style="margin-bottom:12px;">네트워크 오류가 발생했습니다.</div>`;
    btn.disabled = false;
    btn.textContent = '등록';
  }
}

// ── 완료보고서 등록 모달 ──
let selectedCrFile = null;

/** 완료보고서 등록 모달 관련 이벤트 리스너를 초기화한다. 모달 주입 후 호출해야 한다. */
function initCompletedReports() {
  const crUploadArea = document.getElementById('crUploadArea');
  const crFileInput  = document.getElementById('crFileInput');

  crUploadArea.addEventListener('click', () => crFileInput.click());
  crUploadArea.addEventListener('dragover', e => { e.preventDefault(); crUploadArea.classList.add('drag-over'); });
  crUploadArea.addEventListener('dragleave', () => crUploadArea.classList.remove('drag-over'));
  crUploadArea.addEventListener('drop', e => {
    e.preventDefault(); crUploadArea.classList.remove('drag-over');
    if (e.dataTransfer.files[0]) handleCrFile(e.dataTransfer.files[0]);
  });
  crFileInput.addEventListener('change', () => { if (crFileInput.files[0]) handleCrFile(crFileInput.files[0]); });
  document.getElementById('crAiSelect').addEventListener('change', checkCrReady);
}

/** 완료보고서 모달에서 파일을 선택하고 UI를 갱신한다.
 * @param {File} file
 */
function handleCrFile(file) {
  selectedCrFile = file;
  const crUploadArea = document.getElementById('crUploadArea');
  crUploadArea.classList.add('has-file');
  document.getElementById('crUploadText').innerHTML = `<div class="file-selected">✓ ${file.name}</div>`;
  checkCrReady();
}

/** 파일과 AI가 모두 선택됐을 때 완료보고서 등록 버튼을 활성화한다. */
function checkCrReady() {
  const crFileInput = document.getElementById('crFileInput');
  const hasFile = !!(selectedCrFile || crFileInput?.files[0]);
  const hasAi = !!document.getElementById('crAiSelect')?.value;
  const btn = document.getElementById('crSubmitBtn');
  if (btn) btn.disabled = !(hasFile && hasAi);
}

/** 완료보고서 등록 모달을 초기화하고 열어준다. */
async function openCompletedReportModal() {
  selectedCrFile = null;
  const crUploadArea = document.getElementById('crUploadArea');
  const crFileInput  = document.getElementById('crFileInput');
  crUploadArea.classList.remove('has-file');
  document.getElementById('crUploadText').innerHTML = '작성된 보고서 파일을 드래그하거나 클릭하여 선택하세요';
  const crBtn = document.getElementById('crSubmitBtn');
  crBtn.disabled = true;
  crBtn.textContent = '등록 및 분석';
  document.getElementById('completedReportError').innerHTML = '';
  crFileInput.value = '';

  await loadAllAiSelects();
  document.getElementById('completedReportOverlay').classList.add('open');
}

/** 완료 보고서를 서버에 업로드하고 AI 분석 결과를 상세 화면에 반영한다. */
async function submitCompletedReport() {
  const crFileInput = document.getElementById('crFileInput');
  const file = selectedCrFile || crFileInput.files[0];
  const aiProvider = document.getElementById('crAiSelect').value;
  if (!file || !aiProvider) return;

  const btn = document.getElementById('crSubmitBtn');
  btn.disabled = true;
  btn.textContent = '분석 중...';

  const formData = new FormData();
  formData.append('file', file);
  formData.append('ai_provider', aiProvider);

  try {
    const res = await fetch(`/api/report-types/${currentTypeId}/completed-reports`, {
      method: 'POST', body: formData,
    });
    if (res.ok) {
      btn.disabled = false;
      btn.textContent = '등록 및 분석';
      closeModal('completedReportOverlay');
      openTypeDetail(currentTypeId);
      loadReportTypes();
    } else {
      const data = await res.json();
      document.getElementById('completedReportError').innerHTML =
        `<div class="error-box" style="margin-bottom:12px;">${data.detail}</div>`;
      btn.disabled = false;
      btn.textContent = '등록 및 분석';
    }
  } catch (e) {
    document.getElementById('completedReportError').innerHTML =
      `<div class="error-box" style="margin-bottom:12px;">네트워크 오류가 발생했습니다.</div>`;
    btn.disabled = false;
    btn.textContent = '등록 및 분석';
  }
}
