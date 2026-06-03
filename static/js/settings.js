// ══ 관리: API 키 + AWS 자격증명 ══

const MASKED = '••••••••';
const PROVIDER_ERRORS = {};

/** API 키 오류 원인 알림 다이얼로그를 표시한다.
 * @param {string} provider
 */
function showApiKeyError(provider) {
  const label = providerLabel(provider);
  document.getElementById('apiKeyErrorProvider').textContent = `${label} 키가 유효하지 않습니다.`;
  document.getElementById('apiKeyErrorMsg').textContent =
    PROVIDER_ERRORS[provider] || '알 수 없는 오류가 발생했습니다.';
  document.getElementById('apiKeyErrorOverlay').classList.add('open');
}

/** 저장된 API 키 상태를 서버에서 조회하여 입력값과 배지를 반영한다. */
async function loadApiKeys() {
  const res = await fetch('/api/settings');
  const data = await res.json();
  ['claude', 'groq', 'bedrock'].forEach(p => {
    const cap = p.charAt(0).toUpperCase() + p.slice(1);
    const input = document.getElementById('key' + cap);
    const badge = document.getElementById('badge' + cap);
    if (!input) return;
    if (data[p]) {
      input.value = MASKED;
      badge.innerHTML = '<span class="badge badge-valid">사용가능</span>';
    } else {
      input.value = '';
      badge.innerHTML = '';
    }
  });
  loadAwsCredentials();
}

/** API 키를 유효성 검사 후 저장하고 배지를 갱신한다. */
async function saveApiKeys() {
  const providers = ['claude', 'groq', 'bedrock'];
  const btn = document.getElementById('saveApiKeysBtn');
  btn.disabled = true;
  btn.textContent = '검사 중...';

  const toSave = {};
  const results = {};

  for (const p of providers) {
    const cap = p.charAt(0).toUpperCase() + p.slice(1);
    const val = document.getElementById('key' + cap).value;

    if (val === MASKED) { results[p] = 'skipped'; continue; }
    if (!val.trim()) { toSave[p] = ''; results[p] = 'deleted'; continue; }

    const res = await fetch('/api/settings/validate', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ provider: p, api_key: val }),
    });
    const data = await res.json();
    if (data.valid) {
      toSave[p] = val;
      results[p] = 'valid';
    } else {
      results[p] = 'invalid';
      PROVIDER_ERRORS[p] = data.error || '알 수 없는 오류가 발생했습니다.';
    }
  }

  if (Object.keys(toSave).length > 0) {
    await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(toSave),
    });
    loadAllAiSelects();
    showToast('API 키가 저장되었습니다.');
  }

  for (const p of providers) {
    const cap = p.charAt(0).toUpperCase() + p.slice(1);
    const input = document.getElementById('key' + cap);
    const badge = document.getElementById('badge' + cap);
    if (results[p] === 'valid') {
      input.value = MASKED;
      badge.innerHTML = '<span class="badge badge-valid">사용가능</span>';
    } else if (results[p] === 'deleted') {
      input.value = '';
      badge.innerHTML = '';
    } else if (results[p] === 'invalid') {
      badge.innerHTML = `<span class="badge badge-invalid" onclick="showApiKeyError('${p}')">유효하지 않음 ▸</span>`;
    }
  }

  btn.disabled = false;
  btn.textContent = '저장';
}

/** API 키 입력 필드의 텍스트 표시/숨김을 전환한다.
 * @param {string} id
 * @param {HTMLButtonElement} btn
 */
function toggleKey(id, btn) {
  const input = document.getElementById(id);
  input.type = input.type === 'password' ? 'text' : 'password';
  btn.textContent = input.type === 'password' ? '표시' : '숨김';
}

/** 현재 브라우저의 AWS 자격증명 쿠키 상태를 조회하여 배지와 상태 문구를 반영한다. */
async function loadAwsCredentials() {
  const res = await fetch('/api/aws-credentials/status');
  const data = await res.json();
  const badge = document.getElementById('badgeBedrock');
  const status = document.getElementById('awsCredStatus');
  if (data.set) {
    badge.innerHTML = '<span class="badge badge-valid">사용가능</span>';
    status.className = 'form-status';
    status.textContent = `저장됨: ${data.masked_key_id}`;
  } else {
    badge.innerHTML = '<span class="badge-unset">미설정</span>';
    status.textContent = '';
  }
}

/** AWS 임시 자격증명을 서버에 암호화 쿠키로 저장한다. */
async function saveAwsCredentials() {
  const accessKeyId = document.getElementById('awsAccessKeyId').value.trim();
  const secretAccessKey = document.getElementById('awsSecretAccessKey').value.trim();
  const sessionToken = document.getElementById('awsSessionToken').value.trim();
  const status = document.getElementById('awsCredStatus');

  if (!accessKeyId || !secretAccessKey) {
    status.className = 'form-status err';
    status.textContent = 'Access Key ID와 Secret Access Key는 필수입니다.';
    return;
  }

  const res = await fetch('/api/aws-credentials', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ access_key_id: accessKeyId, secret_access_key: secretAccessKey, session_token: sessionToken }),
  });
  const data = await res.json();

  if (data.ok) {
    document.getElementById('awsAccessKeyId').value = '';
    document.getElementById('awsSecretAccessKey').value = '';
    document.getElementById('awsSessionToken').value = '';
    status.className = 'form-status ok';
    status.textContent = `저장됨: ${data.masked_key_id}`;
    document.getElementById('badgeBedrock').innerHTML = '<span class="badge badge-valid">사용가능</span>';
    loadAllAiSelects();
    showToast('AWS 자격증명이 저장되었습니다.');
  } else {
    status.className = 'form-status err';
    status.textContent = data.detail || '저장 실패';
    showToast(data.detail || '자격증명 저장에 실패했습니다.', 'error');
  }
}

/** AWS 자격증명 쿠키를 삭제하고 UI를 초기화한다. */
async function clearAwsCredentials() {
  await fetch('/api/aws-credentials', { method: 'DELETE' });
  document.getElementById('awsAccessKeyId').value = '';
  document.getElementById('awsSecretAccessKey').value = '';
  document.getElementById('awsSessionToken').value = '';
  document.getElementById('awsCredStatus').textContent = '';
  document.getElementById('badgeBedrock').innerHTML = '<span class="badge-unset">미설정</span>';
  loadAllAiSelects();
}
