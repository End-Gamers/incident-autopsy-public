// ══ 로그 분석 탭 ══

let currentAnalysisData = null;

/** 로그 분석 탭 이벤트 리스너를 초기화한다. 모달 주입 후 호출해야 한다. */
function initAnalyzer() {
  const uploadArea = document.getElementById('uploadArea');
  const fileInput  = document.getElementById('fileInput');

  uploadArea.addEventListener('dragover', e => { e.preventDefault(); uploadArea.classList.add('drag-over'); });
  uploadArea.addEventListener('dragleave', () => uploadArea.classList.remove('drag-over'));
  uploadArea.addEventListener('drop', e => {
    e.preventDefault(); uploadArea.classList.remove('drag-over');
    if (e.dataTransfer.files[0]) handleLogFile(e.dataTransfer.files[0]);
  });
  fileInput.addEventListener('change', () => { if (fileInput.files[0]) handleLogFile(fileInput.files[0]); });
  document.getElementById('aiSelect').addEventListener('change', checkReady);
}

/** 선택된 로그 파일 정보를 업로드 영역과 미리보기 카드에 표시하고 분석 버튼 상태를 갱신한다.
 * @param {File} file
 */
function handleLogFile(file) {
  const uploadArea = document.getElementById('uploadArea');
  uploadArea.classList.add('has-file');
  document.getElementById('uploadText').innerHTML = `<div class="file-selected">✓ 파일 선택됨</div>`;

  const preview = document.getElementById('filePreview');
  document.getElementById('previewName').textContent = file.name;
  const sizeMB = file.size < 1024 * 1024
    ? `${(file.size / 1024).toFixed(1)} KB`
    : `${(file.size / 1024 / 1024).toFixed(2)} MB`;

  const reader = new FileReader();
  reader.onload = e => {
    const lines = (e.target.result.match(/\n/g) || []).length + 1;
    document.getElementById('previewMeta').textContent = `${sizeMB}  ·  ${lines.toLocaleString()}줄`;
  };
  reader.readAsText(file);
  document.getElementById('previewMeta').textContent = sizeMB;
  preview.style.display = 'flex';
  checkReady();
}

/** 파일 선택을 초기화하고 미리보기를 숨긴다. */
function clearFile() {
  const uploadArea = document.getElementById('uploadArea');
  const fileInput  = document.getElementById('fileInput');
  fileInput.value = '';
  uploadArea.classList.remove('has-file');
  document.getElementById('uploadText').innerHTML =
    `파일을 드래그하거나&nbsp;<span class="upload-link" onclick="document.getElementById('fileInput').click()">파일 선택</span>`;
  document.getElementById('filePreview').style.display = 'none';
  checkReady();
}

/** 파일 선택 및 AI 선택 여부를 확인하여 분석 시작 버튼을 활성화/비활성화한다. */
function checkReady() {
  const uploadArea = document.getElementById('uploadArea');
  const hasFile = uploadArea?.classList.contains('has-file');
  const hasAI = !!document.getElementById('aiSelect')?.value;
  const btn = document.getElementById('analyzeBtn');
  if (btn) btn.disabled = !(hasFile && hasAI);
}

/** 로그 분석 API를 호출하고 결과를 화면에 렌더링한다. */
async function runAnalyze() {
  const fileInput = document.getElementById('fileInput');
  const file = fileInput.files[0];
  const provider = document.getElementById('aiSelect').value;
  if (!file || !provider) return;

  document.getElementById('analyzeForm').style.display = 'none';
  document.getElementById('analyzingBox').style.display = 'block';
  document.getElementById('analyzeFailBox').style.display = 'none';
  document.getElementById('resultSection').style.display = 'none';
  startLoadingSteps();

  const startTime = Date.now();
  const formData = new FormData();
  formData.append('file', file);
  formData.append('ai_provider', provider);

  try {
    const res = await fetch('/api/analyze', { method: 'POST', body: formData });
    const data = await res.json();
    const elapsed = ((Date.now() - startTime) / 1000).toFixed(1);

    if (!res.ok) {
      finishLoadingSteps();
      document.getElementById('analyzingBox').style.display = 'none';
      document.getElementById('analyzeFailBox').style.display = 'block';
      document.getElementById('analyzeFailMsg').textContent = data.detail || '분석 중 오류가 발생했습니다.';
      return;
    }

    currentAnalysisData = data;
    finishLoadingSteps();
    document.getElementById('analyzingBox').style.display = 'none';
    document.getElementById('resultSection').style.display = 'block';
    document.getElementById('resultMeta').textContent =
      `${file.name}  ·  ${providerLabel(provider)}  ·  ${elapsed}초`;
    document.getElementById('resultAnalysis').innerHTML = renderAnalysisGrid(data.analysis_result);
    document.getElementById('resultReport').textContent = data.report_content || '';

    if (document.getElementById('autoSaveCheck')?.checked) {
      await saveIncident(true);
    }
  } catch (e) {
    finishLoadingSteps();
    document.getElementById('analyzingBox').style.display = 'none';
    document.getElementById('analyzeFailBox').style.display = 'block';
    document.getElementById('analyzeFailMsg').textContent = '네트워크 오류가 발생했습니다.';
  }
}

/** 분석 결과와 원본 로그 파일을 이력 저장 API에 전송하여 DB에 저장한다.
 * @param {boolean} [silent=false] - true면 토스트 알림 생략
 */
async function saveIncident(silent = false) {
  if (!currentAnalysisData) return;
  const fileInput = document.getElementById('fileInput');
  const btn = document.getElementById('saveBtn');
  btn.disabled = true;
  if (!silent) btn.textContent = '저장 중...';

  const formData = new FormData();
  formData.append('data', JSON.stringify(currentAnalysisData));
  if (fileInput.files[0]) formData.append('file', fileInput.files[0]);

  const res = await fetch('/api/reports', { method: 'POST', body: formData });

  if (res.ok) {
    btn.textContent = '✓ 저장됨';
    document.getElementById('saveError').innerHTML = '';
    loadStats();
    if (!silent) showToast('이력에 저장되었습니다.');
    setTimeout(() => resetAnalyze(), 1000);
  } else {
    const data = await res.json();
    document.getElementById('saveError').innerHTML = `<div class="error-box">${data.detail}</div>`;
    btn.disabled = false;
    btn.textContent = '이력에 저장';
    showToast(data.detail || '저장에 실패했습니다.', 'error');
  }
}

/** 로그 분석 화면의 모든 상태를 초기화한다. */
function resetAnalyze() {
  const uploadArea = document.getElementById('uploadArea');
  const fileInput  = document.getElementById('fileInput');
  uploadArea.classList.remove('has-file');
  document.getElementById('uploadText').innerHTML =
    `파일을 드래그하거나&nbsp;<span class="upload-link" onclick="document.getElementById('fileInput').click()">파일 선택</span>`;
  fileInput.value = '';
  document.getElementById('filePreview').style.display = 'none';
  document.getElementById('aiSelect').value = '';
  document.getElementById('analyzeForm').style.display = 'block';
  document.getElementById('analyzingBox').style.display = 'none';
  document.getElementById('resultSection').style.display = 'none';
  document.getElementById('analyzeFailBox').style.display = 'none';
  document.getElementById('analyzeBtn').disabled = true;
  document.getElementById('saveBtn').disabled = false;
  document.getElementById('saveBtn').textContent = '이력에 저장';
  document.getElementById('copyReportBtn').textContent = '복사';
  document.getElementById('saveError').innerHTML = '';
  currentAnalysisData = null;
}

/** 보고서 텍스트를 클립보드에 복사한다. */
async function copyReport() {
  const text = document.getElementById('resultReport').textContent;
  const btn = document.getElementById('copyReportBtn');
  try {
    await navigator.clipboard.writeText(text);
    btn.innerHTML = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg> 복사됨`;
    setTimeout(() => {
      btn.innerHTML = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg> 복사`;
    }, 2000);
  } catch {
    btn.textContent = '실패';
  }
}

// ══ 로딩 스텝 애니메이션 ══
let stepTimers = [];

/** 3단계 로딩 스텝 애니메이션을 초기화하고 순서대로 활성화한다. */
function startLoadingSteps() {
  stepTimers.forEach(t => clearTimeout(t));
  stepTimers = [];
  [1, 2, 3].forEach(i => {
    document.getElementById('step' + i).classList.remove('active', 'done');
    document.getElementById('icon' + i).textContent = '◌';
  });
  function activate(i) {
    if (i > 1) {
      document.getElementById('step' + (i-1)).classList.remove('active');
      document.getElementById('step' + (i-1)).classList.add('done');
      document.getElementById('icon' + (i-1)).textContent = '✓';
    }
    if (i <= 3) {
      document.getElementById('step' + i).classList.add('active');
      document.getElementById('icon' + i).textContent = '⟳';
      if (i < 3) stepTimers.push(setTimeout(() => activate(i + 1), 1400 + Math.random() * 600));
    }
  }
  activate(1);
}

/** 모든 스텝을 완료 상태(✓)로 설정한다. */
function finishLoadingSteps() {
  stepTimers.forEach(t => clearTimeout(t));
  stepTimers = [];
  [1, 2, 3].forEach(i => {
    document.getElementById('step' + i).classList.remove('active');
    document.getElementById('step' + i).classList.add('done');
    document.getElementById('icon' + i).textContent = '✓';
  });
}
