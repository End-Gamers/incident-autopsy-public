// ══ KPI 통계 바 + Chart.js ══

let providerChartInst = null, trendChartInst = null;

/** 이력 데이터를 조회하여 글로벌 KPI 바를 업데이트한다. */
async function loadStats() {
  try {
    const res = await fetch('/api/reports');
    const list = await res.json();
    _historyAll = list;
    updateGlobalKpi(list);
  } catch (e) { /* 통계 로드 실패 시 무시 */ }
}

/** 이력 배열로 글로벌 KPI 바 숫자를 갱신한다.
 * @param {Array} list
 */
function updateGlobalKpi(list) {
  const total = list.length;
  const critical = list.filter(r => (r.analysis_result?.severity || '').toUpperCase() === 'CRITICAL').length;
  const completed = list.filter(r => r.status === 'completed').length;
  const successRate = total > 0 ? Math.round(completed / total * 100) : 0;
  const providerCount = {};
  list.forEach(r => { if (r.ai_provider) providerCount[r.ai_provider] = (providerCount[r.ai_provider] || 0) + 1; });
  const topProvider = Object.entries(providerCount).sort((a, b) => b[1] - a[1])[0];
  animateCount('statTotal', total);
  animateCount('statCritical', critical);
  if (total > 0) animateCount('statSuccessRate', successRate, '%');
  else document.getElementById('statSuccessRate').textContent = '—';
  document.getElementById('statProvider').textContent = topProvider ? providerLabel(topProvider[0]) : '—';
}

/** 숫자를 0에서 target까지 ease-out 카운팅 애니메이션으로 표시한다.
 * @param {string} id
 * @param {number} target
 * @param {string} suffix
 */
function animateCount(id, target, suffix = '') {
  const el = document.getElementById(id);
  if (!el) return;
  if (target === 0) { el.textContent = '0' + suffix; return; }
  const start = Date.now();
  const duration = 900;
  function update() {
    const p = Math.min((Date.now() - start) / duration, 1);
    el.textContent = Math.round((1 - Math.pow(1 - p, 3)) * target) + suffix;
    if (p < 1) requestAnimationFrame(update);
  }
  requestAnimationFrame(update);
}

/** 이력 목록으로 AI 제공사별 도넛 차트와 최근 7일 라인 차트를 렌더링한다.
 * @param {Array} list
 */
function renderCharts(list) {
  const pCount = {};
  list.forEach(r => { if (r.ai_provider) pCount[r.ai_provider] = (pCount[r.ai_provider] || 0) + 1; });
  const pKeys = Object.keys(pCount);

  const centerTextPlugin = {
    id: 'centerText',
    beforeDraw(chart) {
      const { ctx, chartArea: { top, bottom, left, right } } = chart;
      const total = chart.data.datasets[0].data.reduce((a, b) => a + b, 0);
      const cx = (left + right) / 2, cy = (top + bottom) / 2;
      ctx.save();
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillStyle = '#080814';
      ctx.font = '800 22px Pretendard, sans-serif';
      ctx.fillText(total, cx, cy - 9);
      ctx.font = '500 11px Pretendard, sans-serif';
      ctx.fillStyle = 'rgba(8,8,20,0.38)';
      ctx.letterSpacing = '0.06em';
      ctx.fillText('총 건수', cx, cy + 10);
      ctx.restore();
    }
  };

  if (providerChartInst) providerChartInst.destroy();
  const pCtx = document.getElementById('providerChart');
  if (pCtx) {
    providerChartInst = new Chart(pCtx, {
      type: 'doughnut',
      data: {
        labels: pKeys.map(providerLabel),
        datasets: [{ data: pKeys.map(p => pCount[p]), backgroundColor: pKeys.map(providerColor), borderColor: 'rgba(255,255,255,0.7)', borderWidth: 3 }]
      },
      options: {
        cutout: '68%',
        plugins: { legend: { labels: { color: 'rgba(8,8,20,0.50)', font: { family: 'Pretendard', size: 12 }, padding: 16 } } }
      },
      plugins: [centerTextPlugin]
    });
  }

  const days = [], dayCounts = {};
  for (let i = 6; i >= 0; i--) {
    const d = new Date(); d.setDate(d.getDate() - i);
    const key = formatDate(d);
    days.push(key); dayCounts[key] = 0;
  }
  list.forEach(r => {
    const d = new Date(r.created_at);
    const key = formatDate(d);
    if (key in dayCounts) dayCounts[key]++;
  });

  if (trendChartInst) trendChartInst.destroy();
  const tCtx = document.getElementById('trendChart');
  if (tCtx) {
    trendChartInst = new Chart(tCtx, {
      type: 'line',
      data: {
        labels: days,
        datasets: [{ label: '장애 건수', data: days.map(d => dayCounts[d]), borderColor: '#5B21B6', backgroundColor: 'rgba(91,33,182,0.07)', fill: true, tension: 0.4, pointBackgroundColor: '#5B21B6', pointRadius: 4, pointHoverRadius: 6 }]
      },
      options: {
        scales: {
          x: { ticks: { color: 'rgba(8,8,20,0.40)', font: { family: 'Inter', size: 11 } }, grid: { color: 'rgba(8,8,20,0.06)' } },
          y: { ticks: { color: 'rgba(8,8,20,0.40)', font: { family: 'Inter', size: 11 }, stepSize: 1 }, grid: { color: 'rgba(8,8,20,0.06)' }, beginAtZero: true }
        },
        plugins: { legend: { display: false } }
      }
    });
  }
}
