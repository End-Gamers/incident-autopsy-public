/**
 * AI 제공사 드롭다운 통합 로더
 * .ai-provider-select 클래스를 가진 모든 <select>를 한 번의 API 호출로 갱신한다.
 */

/** 등록된 AI 제공사 목록을 조회하여 페이지 내 모든 AI 선택 드롭다운을 갱신한다. */
async function loadAllAiSelects() {
  let providers = [];
  try {
    const res = await fetch('/api/available-providers');
    providers = await res.json();
  } catch (_) {}

  document.querySelectorAll('.ai-provider-select').forEach(sel => {
    const prev = sel.value;
    sel.innerHTML = `<option value="">${sel.dataset.placeholder || 'AI 선택'}</option>`;
    providers.forEach(p => {
      const opt = document.createElement('option');
      opt.value = p;
      opt.textContent = providerLabel(p);
      sel.appendChild(opt);
    });
    // 이전 선택값 복원 (해당 제공사가 여전히 사용 가능한 경우)
    if (prev && providers.includes(prev)) sel.value = prev;
    // 제공사가 1개뿐이면 자동 선택
    if (providers.length === 1) sel.value = providers[0];
  });

  // 로그 분석 탭의 analyzeBtn 상태 갱신
  if (typeof checkReady === 'function') checkReady();
}

/** 하위 호환 래퍼 — 기존 코드에서 loadAvailableProviders() 호출 시 동작 */
async function loadAvailableProviders() {
  await loadAllAiSelects();
}
