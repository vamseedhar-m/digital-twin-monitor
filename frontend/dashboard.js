// Sensor chart configuration
const SENSORS = [
  {
    key: 'T30', label: 'T30', desc: 'HPC Outlet Temperature (°R)', color: '#60a5fa', decimals: 2,
    meaning: 'Temperature leaving the High-Pressure Compressor — rises as compressor blades erode or foul, signalling early-stage thermal degradation.',
  },
  {
    key: 'T50', label: 'T50', desc: 'LPT Outlet Temperature (°R)', color: '#f97316', decimals: 2,
    meaning: 'Primary degradation indicator — rises ~0.14 °R/cycle at baseline; accelerates as HPC fouling forces the turbine to work harder.',
  },
  {
    key: 'Ps30', label: 'Ps30', desc: 'HPC Static Pressure (psia)', color: '#a78bfa', decimals: 2,
    meaning: 'Static pressure at the HPC outlet — tracks compressor delivery efficiency; slow upward drift reflects the engine\'s changing operating point as it ages.',
  },
  {
    key: 'phi', label: 'phi', desc: 'Fuel Flow / Ps30 Ratio', color: '#34d399', decimals: 2,
    meaning: 'Ratio of fuel flow to compressor exit pressure — reveals how the fuel control system adjusts delivery to maintain thrust as compressor efficiency changes.',
  },
  {
    key: 'W32', label: 'W32', desc: 'LPT Coolant Bleed (lb/s)', color: '#fb7185', decimals: 2,
    meaning: 'Cooling air bled to protect Low-Pressure Turbine components — decreases gradually over engine life as the turbine section\'s thermal environment shifts.',
  },
];

const MAX_POINTS = 60;
const charts = {};
let evtSource = null;
let currentSpeed = 1;

// --- Chart.js default theme ---
Chart.defaults.color = '#8aacca';
Chart.defaults.borderColor = '#1e2d45';
Chart.defaults.font.family = "'JetBrains Mono', 'Fira Code', monospace";
Chart.defaults.font.size = 10;

function createChart(sensor) {
  const wrapper = document.createElement('div');
  wrapper.className = 'chart-card';
  wrapper.id = `card-${sensor.key}`;
  wrapper.innerHTML = `
    <div class="chart-header">
      <span class="chart-name">${sensor.label}</span>
      <span class="chart-desc">${sensor.desc}</span>
      <span class="fault-indicator" id="fault-${sensor.key}">⚡ FAULT</span>
      <span class="chart-value" id="val-${sensor.key}">—</span>
    </div>
    <div class="chart-canvas-wrapper">
      <canvas id="chart-${sensor.key}"></canvas>
    </div>
    <div class="chart-meaning">${sensor.meaning}</div>
  `;
  document.getElementById('charts-container').appendChild(wrapper);

  const ctx = document.getElementById(`chart-${sensor.key}`).getContext('2d');
  charts[sensor.key] = new Chart(ctx, {
    type: 'line',
    data: {
      labels: [],
      datasets: [{
        data: [],
        borderColor: sensor.color,
        borderWidth: 1.5,
        pointRadius: 0,
        pointHoverRadius: 3,
        fill: true,
        backgroundColor: hexToRgba(sensor.color, 0.06),
        tension: 0.3,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 0 },
      plugins: { legend: { display: false }, tooltip: {
        callbacks: {
          title: (items) => `Cycle ${items[0].label}`,
          label: (item) => ` ${sensor.label}: ${item.raw.toFixed(sensor.decimals)}`,
        },
        backgroundColor: '#0f1623',
        borderColor: '#1e2d45',
        borderWidth: 1,
        titleColor: '#5a7090',
        bodyColor: '#c8d6ef',
        padding: 8,
      }},
      scales: {
        x: {
          ticks: { maxTicksLimit: 6, maxRotation: 0 },
          grid: { color: '#1e2d4540' },
        },
        y: {
          ticks: { maxTicksLimit: 4 },
          grid: { color: '#1e2d4540' },
        },
      },
    },
  });
}

function hexToRgba(hex, alpha) {
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return `rgba(${r},${g},${b},${alpha})`;
}

function pushReading(reading) {
  const label = String(reading.cycle);
  const injected = reading.injected_sensors || [];

  SENSORS.forEach(sensor => {
    const chart = charts[sensor.key];
    const val = reading[sensor.key];

    chart.data.labels.push(label);
    chart.data.datasets[0].data.push(val);
    if (chart.data.labels.length > MAX_POINTS) {
      chart.data.labels.shift();
      chart.data.datasets[0].data.shift();
    }
    chart.update('none');

    // Update live value display
    const valEl = document.getElementById(`val-${sensor.key}`);
    valEl.textContent = val.toFixed(sensor.decimals);
    valEl.className = 'chart-value' + (injected.includes(sensor.key) ? ' anomalous' : '');

    // Fault indicator
    const faultEl = document.getElementById(`fault-${sensor.key}`);
    faultEl.className = 'fault-indicator' + (injected.includes(sensor.key) ? ' active' : '');
  });

  // Update cycle display
  document.getElementById('cycle-val').textContent = reading.cycle;
  document.getElementById('cycle-max').textContent = '192';

  updateHealth(reading.health);
}

function updateHealth(health) {
  const badge = document.getElementById('health-badge');
  const label = document.getElementById('health-label');
  badge.className = 'health-badge ' + health.toLowerCase();
  label.textContent = health;
}

function showAnalysis(workOrder) {
  const box = document.getElementById('commentary-box');
  const meta = document.getElementById('commentary-meta');
  const reasoning = document.getElementById('commentary-reasoning');

  box.className = 'commentary-content has-data';
  meta.textContent = `Cycle ${workOrder.cycle} · ${workOrder.anomaly_type.replace(/_/g, ' ')} · ${workOrder.severity}`;
  reasoning.textContent = workOrder.reasoning || workOrder.recommended_action || '';

  // Update health badge from analysis severity
  if (['HIGH', 'CRITICAL'].includes(workOrder.severity) && workOrder.anomaly_type !== 'nominal') {
    updateHealth('CRITICAL');
  } else if (workOrder.severity === 'MEDIUM' && workOrder.anomaly_type !== 'nominal') {
    updateHealth('WARNING');
  }

  document.getElementById('analyzing-spinner').className = 'analyzing-spinner';

  // If non-nominal, add to work order panel too
  if (workOrder.anomaly_type !== 'nominal') {
    prependWorkOrder(workOrder);
  }
}

function prependWorkOrder(wo) {
  const list = document.getElementById('wo-list');
  const empty = document.getElementById('wo-empty');
  if (empty) empty.remove();

  const typeLabel = wo.anomaly_type.replace(/_/g, ' ')
    .replace(/\b\w/g, c => c.toUpperCase());

  const card = document.createElement('div');
  card.className = `wo-card severity-${wo.severity}`;
  card.innerHTML = `
    <div class="wo-header">
      <span class="wo-badge ${wo.severity}">${wo.severity}</span>
      <span class="wo-type">${typeLabel}</span>
      <span class="wo-cycle">C${wo.cycle}</span>
    </div>
    <div class="wo-action">${wo.recommended_action}</div>
    <div class="wo-rul">RUL: ${wo.rul_estimate} · Confidence: ${Math.round(wo.confidence * 100)}%</div>
  `;
  list.prepend(card);
}

function showToast(msg, duration = 3000) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), duration);
}

// --- SSE connection ---
function connectSSE() {
  if (evtSource) evtSource.close();
  evtSource = new EventSource('/stream');

  evtSource.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === 'reading') {
      pushReading(msg.data);
    } else if (msg.type === 'analyzing') {
      document.getElementById('analyzing-spinner').className = 'analyzing-spinner active';
    } else if (msg.type === 'analysis') {
      showAnalysis(msg.data);
    } else if (msg.type === 'reset') {
      resetDashboard();
    } else if (msg.type === 'complete') {
      showToast('Engine run complete — all 192 cycles streamed.');
      setPlayingState(false);
    }
  };

  evtSource.onerror = () => {
    // Reconnect after 3s on disconnect
    setTimeout(connectSSE, 3000);
  };
}

function resetDashboard() {
  SENSORS.forEach(sensor => {
    const chart = charts[sensor.key];
    chart.data.labels = [];
    chart.data.datasets[0].data = [];
    chart.update('none');
    document.getElementById(`val-${sensor.key}`).textContent = '—';
    document.getElementById(`val-${sensor.key}`).className = 'chart-value';
    document.getElementById(`fault-${sensor.key}`).className = 'fault-indicator';
  });

  document.getElementById('cycle-val').textContent = '0';
  updateHealth('NOMINAL');

  document.getElementById('commentary-meta').textContent = '';
  document.getElementById('commentary-reasoning').textContent = 'Waiting for stream to start. Click ▶ Start to begin monitoring.';
  document.getElementById('commentary-box').className = 'commentary-content';

  const list = document.getElementById('wo-list');
  list.innerHTML = '<div class="empty-state" id="wo-empty">No anomalies detected yet.<br>Start streaming to begin monitoring.</div>';

  document.getElementById('analyzing-spinner').className = 'analyzing-spinner';
  setPlayingState(false);
}

function setPlayingState(playing) {
  document.getElementById('btn-play').disabled = playing;
  document.getElementById('btn-pause').disabled = !playing;
}

// --- Controls ---
async function apiPost(path, body = {}) {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return res.json();
}

async function play() {
  await apiPost('/control', { action: 'play' });
  setPlayingState(true);
}

async function pause() {
  await apiPost('/control', { action: 'pause' });
  setPlayingState(false);
}

async function reset() {
  await apiPost('/control', { action: 'reset' });
}

async function setSpeed(multiplier) {
  currentSpeed = multiplier;
  await apiPost('/control', { action: 'speed', speed_multiplier: multiplier });
  document.querySelectorAll('.speed-btn').forEach(b => {
    b.classList.toggle('active', parseFloat(b.dataset.speed) === multiplier);
  });
}

async function analyzeNow() {
  document.getElementById('analyzing-spinner').className = 'analyzing-spinner active';
  await apiPost('/analyze');
  showToast('Analysis triggered — waiting for Claude…');
}

// --- Inject fault modal ---
function openInjectModal() {
  document.getElementById('inject-modal').classList.add('open');
  updateMagnitudeDisplay();
}

function closeInjectModal() {
  document.getElementById('inject-modal').classList.remove('open');
}

function updateMagnitudeDisplay() {
  const val = document.getElementById('magnitude-slider').value;
  const pct = ((parseFloat(val) - 1) * 100).toFixed(0);
  document.getElementById('magnitude-display').textContent = `+${pct}%`;
}

async function executeFaultInjection() {
  const sensor = document.getElementById('sensor-select').value;
  const magnitude = parseFloat(document.getElementById('magnitude-slider').value);
  const duration = parseInt(document.getElementById('duration-select').value);

  await apiPost('/inject-fault', { sensor, magnitude, duration_cycles: duration });
  closeInjectModal();
  showToast(`Fault injected: ${sensor} spiked ${((magnitude - 1) * 100).toFixed(0)}% for ${duration} cycles`);
}

// --- API Key modal ---
function openKeyModal() {
  document.getElementById('api-key-input').value = '';
  document.getElementById('key-status').textContent = '';
  document.getElementById('key-status').className = 'key-status';
  document.getElementById('key-modal').classList.add('open');
  setTimeout(() => document.getElementById('api-key-input').focus(), 50);
}

function closeKeyModal() {
  document.getElementById('key-modal').classList.remove('open');
}

function setKeyDot(active) {
  const dot = document.getElementById('key-dot');
  dot.classList.toggle('active', active);
  const label = document.querySelector('.key-label');
  label.textContent = active ? 'Key Set' : 'Set Key';
}

async function saveApiKey() {
  const key = document.getElementById('api-key-input').value.trim();
  const statusEl = document.getElementById('key-status');
  if (!key.startsWith('sk-ant-')) {
    statusEl.textContent = 'Key must start with sk-ant-';
    statusEl.className = 'key-status error';
    return;
  }
  try {
    const res = await fetch('/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ api_key: key }),
    });
    if (res.ok) {
      setKeyDot(true);
      closeKeyModal();
      showToast('API key saved — analyses will use your key.');
    } else {
      const data = await res.json();
      statusEl.textContent = data.detail || 'Failed to save key.';
      statusEl.className = 'key-status error';
    }
  } catch {
    statusEl.textContent = 'Could not reach server.';
    statusEl.className = 'key-status error';
  }
}

async function clearApiKey() {
  await fetch('/config', { method: 'DELETE' });
  setKeyDot(false);
  closeKeyModal();
  showToast('API key cleared — server default key will be used.');
}

// --- Init ---
document.addEventListener('DOMContentLoaded', () => {
  SENSORS.forEach(createChart);
  connectSSE();

  document.getElementById('btn-play').addEventListener('click', play);
  document.getElementById('btn-pause').addEventListener('click', pause);
  document.getElementById('btn-reset').addEventListener('click', reset);
  document.getElementById('btn-analyze').addEventListener('click', analyzeNow);
  document.getElementById('btn-inject').addEventListener('click', openInjectModal);

  document.querySelectorAll('.speed-btn').forEach(b => {
    b.addEventListener('click', () => setSpeed(parseFloat(b.dataset.speed)));
  });

  document.getElementById('magnitude-slider').addEventListener('input', updateMagnitudeDisplay);

  document.getElementById('btn-inject-execute').addEventListener('click', executeFaultInjection);
  document.getElementById('btn-inject-cancel').addEventListener('click', closeInjectModal);

  document.getElementById('inject-modal').addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeInjectModal();
  });

  // Key modal
  document.getElementById('btn-key').addEventListener('click', openKeyModal);
  document.getElementById('btn-key-cancel').addEventListener('click', closeKeyModal);
  document.getElementById('btn-key-save').addEventListener('click', saveApiKey);
  document.getElementById('btn-key-clear').addEventListener('click', clearApiKey);
  document.getElementById('key-modal').addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeKeyModal();
  });
  document.getElementById('api-key-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') saveApiKey();
  });

  // Sync key indicator on load
  fetch('/config').then(r => r.json()).then(d => setKeyDot(d.key_set)).catch(() => {});

  // About modal
  document.getElementById('btn-about').addEventListener('click', () => {
    document.getElementById('about-modal').classList.add('open');
  });
  document.getElementById('btn-about-close').addEventListener('click', () => {
    document.getElementById('about-modal').classList.remove('open');
  });
  document.getElementById('about-modal').addEventListener('click', (e) => {
    if (e.target === e.currentTarget) document.getElementById('about-modal').classList.remove('open');
  });
});
