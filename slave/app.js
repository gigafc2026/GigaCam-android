'use strict';

/* GigaCam — halaman kamera HP. Menangkap kamera dan mengirim JPEG via WSS. */

const $ = (id) => document.getElementById(id);

const els = {
  dot: $('statusDot'),
  pill: $('slotPill'),
  insecureCard: $('insecureCard'),
  insecureText: $('insecureText'),
  httpsLink: $('httpsLink'),
  connCard: $('connCard'),
  connDetail: $('connDetail'),
  retryButton: $('retryButton'),
  pairView: $('pairView'),
  pairButton: $('pairButton'),
  pinInput: $('pinInput'),
  nameInput: $('nameInput'),
  pairError: $('pairError'),
  serverHint: $('serverHint'),
  camView: $('camView'),
  video: $('video'),
  canvas: $('canvas'),
  overlay: $('overlay'),
  overlayText: $('overlayText'),
  slotBadge: $('slotBadge'),
  statFps: $('statFps'),
  statRate: $('statRate'),
  statSize: $('statSize'),
  facingSelect: $('facingSelect'),
  resSelect: $('resSelect'),
  qualitySelect: $('qualitySelect'),
  fpsSelect: $('fpsSelect'),
  startButton: $('startButton'),
  stopButton: $('stopButton'),
  resetButton: $('resetButton'),
  camError: $('camError'),
};

function uuid() {
  if (window.crypto && typeof window.crypto.randomUUID === 'function') {
    return window.crypto.randomUUID();
  }
  return 'id-' + Math.random().toString(36).slice(2) + Date.now().toString(36);
}

const state = {
  info: null,
  token: localStorage.getItem('gigacam.token') || '',
  deviceId: (() => {
    let id = localStorage.getItem('gigacam.device');
    if (!id) {
      id = uuid();
      localStorage.setItem('gigacam.device', id);
    }
    return id;
  })(),
  deviceName: localStorage.getItem('gigacam.name') || '',
  ws: null,
  wsPingTimer: null,
  stream: null,
  running: false,
  starting: false,
  inFlight: false,
  timer: null,
  reconnectTimer: null,
  reconnectAttempts: 0,
  wakeLock: null,
  sent: 0,
  sentBytes: 0,
  dropped: 0,
  lastSent: 0,
  lastBytes: 0,
  slot: null,
};

// ------------------------------------------------------------------ helpers
function show(el, visible) {
  if (!el) return;
  el.classList.toggle('hidden', !visible);
}

function setDot(kind) {
  els.dot.className = 'dot' + (kind ? ' ' + kind : '');
}

function setPill(text) {
  els.pill.textContent = text;
}

function showError(el, message) {
  if (!message) {
    show(el, false);
    el.textContent = '';
    return;
  }
  el.textContent = message;
  show(el, true);
}

function overlay(text) {
  if (!text) {
    show(els.overlay, false);
    return;
  }
  els.overlayText.textContent = text;
  show(els.overlay, true);
}

function currentSettings() {
  const option =
    els.resSelect.selectedOptions && els.resSelect.selectedOptions[0];
  return {
    width: Number(els.resSelect.value || 1280),
    height: Number((option && option.dataset.height) || 720),
    quality: Number(els.qualitySelect.value || 0.62),
    fps: Number(els.fpsSelect.value || 24),
    facing: els.facingSelect.value,
  };
}

function paint() {
  const live = state.running && state.ws && state.ws.readyState === 1;
  // Tombol hanya mati saat sudah streaming / sedang menyiapkan. Jangan pernah
  // bergantung pada state.stream: stream baru dibuat setelah tombol ditekan.
  els.startButton.disabled = state.running || state.starting;
  els.stopButton.disabled = !state.running;
  setDot(live ? 'live' : state.running ? 'busy' : '');
  if (state.slot !== null) {
    els.slotBadge.textContent = 'Slot ' + (state.slot + 1);
    setPill('kamera ' + (state.slot + 1) + ' aktif');
  } else if (state.token) {
    setPill('siap');
  }
  const s = currentSettings();
  els.statSize.textContent = s.width + '×' + s.height;
  if (state.stream) {
    els.video.classList.toggle('mirror', s.facing === 'user');
  }
}

// --------------------------------------------------------------------- init

const API_TIMEOUT_MS = 8000;

/**
 * fetch() + timeout + satu kali ulangan, dengan pesan galat yang berguna.
 *
 * Pemanggilan fetch() polos di HP sering hanya menghasilkan
 * "NetworkError: network error when attempting to fetch resource" tanpa
 * keterangan: sertifikat ditolak, alamat/IP master berubah, atau permintaan
 * diarahkan ke port lain. Di sini setiap kegagalan diterjemahkan menjadi teks
 * yang bisa ditindaklanjuti, dan alamat yang sedang dipakai ikut ditampilkan.
 */
async function fetchJson(url, options = {}, attempts = 2) {
  let lastError = null;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = controller
      ? setTimeout(() => controller.abort(), API_TIMEOUT_MS)
      : null;
    try {
      const res = await fetch(url, {
        cache: 'no-store',
        ...options,
        signal: controller ? controller.signal : undefined,
      });
      const text = await res.text();
      let data = {};
      try {
        data = text ? JSON.parse(text) : {};
      } catch (e) {
        data = {};
      }
      if (!res.ok) {
        throw new Error(
          (data && data.error) || 'Master menjawab HTTP ' + res.status + ' untuk ' + url
        );
      }
      return data;
    } catch (err) {
      lastError = err;
      if (attempt + 1 < attempts) {
        await new Promise((resolve) => setTimeout(resolve, 500 * (attempt + 1)));
      }
    } finally {
      if (timer) clearTimeout(timer);
    }
  }
  throw lastError || new Error('Tidak bisa menghubungi master.');
}

function describeFetchError(err) {
  if (err && err.name === 'AbortError') {
    return 'Master tidak menjawab dalam ' + Math.round(API_TIMEOUT_MS / 1000) + ' detik.';
  }
  if (err && err.name === 'NetworkError') {
    return 'Koneksi ke master ditolak (jaringan atau sertifikat HTTPS).';
  }
  return (err && err.message) || 'Koneksi ke master gagal.';
}

function showConnectionProblem(err) {
  setPill('tidak tersambung');
  setDot('');
  show(els.pairView, false);
  show(els.camView, false);
  if (!els.connCard) {
    return;
  }
  // Alamat yang sedang dipakai ikut ditampilkan: kalau IP PC berubah (atau PWA
  // lama dibuka dari cache), di sini langsung terlihat alamat mana yang gagal.
  els.connDetail.textContent =
    describeFetchError(err) + ' Alamat yang dibuka: ' + location.origin + '/';
  show(els.connCard, true);
}

async function init() {
  const insecure = !window.isSecureContext;
  if (insecure) show(els.insecureCard, true);
  show(els.connCard, false);

  els.nameInput.value = state.deviceName || '';

  if (els.retryButton && !els.retryButton.dataset.wired) {
    els.retryButton.dataset.wired = '1';
    els.retryButton.addEventListener('click', () => {
      show(els.connCard, false);
      init();
    });
  }

  try {
    state.info = await fetchJson('/api/info');
  } catch (err) {
    showConnectionProblem(err);
    return;
  }

  buildResolutionOptions();
  els.serverHint.textContent =
    'Master v' + (state.info.version || '?') + ' • maksimal ' +
    (state.info.maxCameras || 8) + ' kamera • ' +
    (state.info.freeSlots || 0) + ' slot kosong';

  if (state.info.secureContext === false) {
    // Master dijalankan dengan --no-tls: tidak ada versi HTTPS untuk dituju.
    els.insecureText.textContent =
      'Master berjalan tanpa HTTPS, sehingga browser memblokir kamera. ' +
      'Jalankan ulang GigaCam tanpa opsi --no-tls, lalu muat ulang halaman ini.';
    show(els.httpsLink, false);
    show(els.insecureCard, true);
  } else if (insecure) {
    const port = state.info.httpPort || 8443;
    const target = 'https://' + location.hostname + ':' + port + '/';
    els.httpsLink.href = target;
    els.httpsLink.textContent = 'Buka ' + target;
    els.insecureText.textContent =
      'Browser hanya mengizinkan kamera lewat HTTPS. Buka alamat di bawah dan ' +
      'terima peringatan sertifikat (Lanjutan → Lanjutkan).';
    show(els.httpsLink, true);
    show(els.insecureCard, true);
  }

  if (state.token) {
    show(els.pairView, false);
    show(els.camView, true);
    overlay('Tekan "Mulai kirim" untuk menyambung');
    paint();
  } else {
    show(els.pairView, true);
    show(els.camView, false);
  }
}

function buildResolutionOptions() {
  const capture = (state.info && state.info.capture) || {};
  const presets = capture.presets || [
    { label: '720p', width: 1280, height: 720 },
    { label: '1080p', width: 1920, height: 1080 },
  ];
  els.resSelect.innerHTML = '';
  presets.forEach((preset, index) => {
    const option = document.createElement('option');
    option.value = String(preset.width);
    option.dataset.height = String(preset.height);
    option.textContent = preset.label;
    if (preset.width === (capture.defaultWidth || 1280)) option.selected = true;
    els.resSelect.appendChild(option);
  });
  if (capture.defaultFps) {
    const match = Array.from(els.fpsSelect.options).find(
      (opt) => Number(opt.value) === Number(capture.defaultFps)
    );
    if (match) els.fpsSelect.value = match.value;
  }
  if (capture.jpegQuality) {
    const near = Array.from(els.qualitySelect.options).reduce((best, opt) =>
      Math.abs(Number(opt.value) - capture.jpegQuality) < Math.abs(Number(best.value) - capture.jpegQuality)
        ? opt
        : best
    );
    els.qualitySelect.value = near.value;
  }
}

// ------------------------------------------------------------------ pairing
async function pair(pin) {
  const name = (els.nameInput.value || '').trim() || 'HP';
  state.deviceName = name;
  localStorage.setItem('gigacam.name', name);
  const data = await fetchJson('/api/pair', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pin, deviceId: state.deviceId, name }),
  });
  state.token = data.token;
  localStorage.setItem('gigacam.token', data.token);
  if (data.wsUrl && state.info) state.info.wsUrl = data.wsUrl;
}

async function handlePairClick() {
  const pin = (els.pinInput.value || '').trim();
  showError(els.pairError, '');
  if (!/^\d{4,8}$/.test(pin)) {
    showError(els.pairError, 'PIN harus berupa angka.');
    return;
  }
  els.pairButton.disabled = true;
  els.pairButton.textContent = 'Menyambungkan…';
  try {
    await pair(pin);
    show(els.pairView, false);
    show(els.camView, true);
    overlay('Tekan "Mulai kirim" untuk menyambung');
    paint();
  } catch (err) {
    showError(els.pairError, err.message);
  } finally {
    els.pairButton.disabled = false;
    els.pairButton.textContent = 'Sambungkan';
  }
}

// ------------------------------------------------------------------- socket
// WebSocket selalu satu origin dengan halaman (/ws di port yang sama), jadi
// sertifikat yang sudah diterima untuk halaman ikut berlaku. Fallback dari
// location dipakai bila jawaban server masih versi lama.
function wsUrlFor() {
  if (state.info && state.info.wsUrl) return state.info.wsUrl;
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return scheme + '//' + location.host + '/ws';
}

function connectSocket() {
  return new Promise((resolve, reject) => {
    const url = wsUrlFor();
    let settled = false;
    const socket = new WebSocket(url);
    socket.binaryType = 'arraybuffer';
    state.ws = socket;

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      try { socket.close(); } catch (e) {}
      reject(new Error('Koneksi ke master timeout.'));
    }, 10000);

    socket.onopen = () => {
      socket.send(
        JSON.stringify({
          type: 'hello',
          token: state.token,
          deviceId: state.deviceId,
          name: state.deviceName || 'HP',
        })
      );
    };

    socket.onmessage = (event) => {
      if (typeof event.data !== 'string') return;
      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch (e) {
        return;
      }
      if (msg.type === 'welcome') {
        state.slot = msg.slot;
        state.reconnectAttempts = 0;
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          resolve(msg);
        }
        paint();
      } else if (msg.type === 'error') {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          reject(new Error(msg.message || 'Master menolak koneksi.'));
        }
      }
    };

    // Jangan menolak dari onerror: browser selalu memanggil onclose sesudahnya,
    // dan di situ kita tahu kode/alasan sebenarnya dari master.
    socket.onerror = () => {};

    socket.onclose = (event) => {
      state.ws = null;
      state.slot = null;
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        let reason;
        if (event.code === 4001) {
          reason = 'Token tidak valid (master mungkin baru dijalankan ulang). Masukkan PIN lagi.';
        } else if (event.code === 4029) {
          reason = 'Master sudah menerima jumlah maksimal kamera.';
        } else if (event.code === 4002) {
          reason = 'Format pesan awal ditolak master. Muat ulang halaman ini.';
        } else if (event.code === 1006 || event.code === 1005) {
          reason =
            'Tidak bisa menyambung ke master (jaringan atau sertifikat). ' +
            'Pastikan satu Wi-Fi, buka halaman ini lewat https, lalu muat ulang.';
        } else {
          reason = 'Master menutup koneksi (' + event.code + ').';
        }
        reject(new Error(reason));
        return;
      }
      if (state.running) {
        overlay('Koneksi terputus, mencoba menyambung ulang…');
        paint();
        scheduleReconnect();
      }
    };
  });
}

function scheduleReconnect() {
  if (state.reconnectTimer || !state.running) return;
  state.reconnectTimer = setTimeout(async () => {
    state.reconnectTimer = null;
    try {
      await connectSocket();
      overlay(null);
      paint();
    } catch (err) {
      state.reconnectAttempts += 1;
      if (state.reconnectAttempts >= 15) {
        stopAll(err.message || 'Koneksi terputus.');
      } else {
        scheduleReconnect();
      }
    }
  }, 1500);
}

// ------------------------------------------------------------------- kamera
async function openCamera() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    throw new Error('Browser ini tidak mendukung akses kamera.');
  }
  const s = currentSettings();
  if (state.stream) {
    state.stream.getTracks().forEach((track) => track.stop());
    state.stream = null;
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: false,
    video: {
      facingMode: s.facing,
      width: { ideal: s.width },
      height: { ideal: s.height },
      frameRate: { ideal: Math.max(24, s.fps) },
    },
  });
  state.stream = stream;
  els.video.srcObject = stream;
  els.video.classList.toggle('mirror', s.facing === 'user');
  await els.video.play().catch(() => {});
  try {
    const track = stream.getVideoTracks()[0];
    if (track && track.getSettings) {
      const settings = track.getSettings();
      if (settings.width && settings.height) {
        els.statSize.textContent = settings.width + '×' + settings.height;
      }
    }
  } catch (e) {}
}

function closeCamera() {
  if (state.stream) {
    state.stream.getTracks().forEach((track) => track.stop());
    state.stream = null;
  }
  els.video.srcObject = null;
}

// ------------------------------------------------------------------ capture
function prepareCanvas() {
  const s = currentSettings();
  els.canvas.width = s.width;
  els.canvas.height = s.height;
}

function capture() {
  if (!state.running) return;
  const socket = state.ws;
  if (!socket || socket.readyState !== 1) return;
  const video = els.video;
  if (!video.videoWidth || !video.videoHeight) return;
  if (socket.bufferedAmount > 2.5 * 1024 * 1024) {
    state.dropped += 1;
    return;
  }
  if (state.inFlight) return;

  const s = currentSettings();
  const targetRatio = s.width / s.height;
  const vw = video.videoWidth;
  const vh = video.videoHeight;
  let sw = vw;
  let sh = vh;
  if (vw / vh > targetRatio) {
    sw = Math.round(vh * targetRatio);
  } else {
    sh = Math.round(vw / targetRatio);
  }
  const sx = Math.round((vw - sw) / 2);
  const sy = Math.round((vh - sh) / 2);

  const ctx = els.canvas.getContext('2d', { alpha: false });
  ctx.drawImage(video, sx, sy, sw, sh, 0, 0, els.canvas.width, els.canvas.height);

  state.inFlight = true;
  els.canvas.toBlob(
    (blob) => {
      state.inFlight = false;
      if (!blob) return;
      const active = state.ws;
      if (!active || active.readyState !== 1) return;
      blob
        .arrayBuffer()
        .then((buffer) => {
          if (!state.ws || state.ws.readyState !== 1) return;
          try {
            state.ws.send(buffer);
            state.sent += 1;
            state.sentBytes += buffer.byteLength;
          } catch (e) {}
        })
        .catch(() => {});
    },
    'image/jpeg',
    s.quality
  );
}

function startLoop() {
  stopLoop();
  const s = currentSettings();
  prepareCanvas();
  state.timer = setInterval(capture, Math.round(1000 / s.fps));
}

function stopLoop() {
  if (state.timer) {
    clearInterval(state.timer);
    state.timer = null;
  }
}

function startStats() {
  stopStats();
  state.lastSent = state.sent;
  state.lastBytes = state.sentBytes;
  state.statsTimer = setInterval(() => {
    const sent = state.sent - state.lastSent;
    const bytes = state.sentBytes - state.lastBytes;
    state.lastSent = state.sent;
    state.lastBytes = state.sentBytes;
    els.statFps.textContent = String(sent);
    els.statRate.textContent = ((bytes * 8) / 1e6).toFixed(2);
  }, 1000);
}

function stopStats() {
  if (state.statsTimer) {
    clearInterval(state.statsTimer);
    state.statsTimer = null;
  }
  els.statFps.textContent = '0';
  els.statRate.textContent = '0';
}

// ---------------------------------------------------------------- wake lock
async function requestWakeLock() {
  try {
    if ('wakeLock' in navigator && navigator.wakeLock) {
      state.wakeLock = await navigator.wakeLock.request('screen');
      state.wakeLock.addEventListener('release', () => {
        state.wakeLock = null;
      });
    }
  } catch (e) {}
}

function releaseWakeLock() {
  if (state.wakeLock) {
    try { state.wakeLock.release(); } catch (e) {}
    state.wakeLock = null;
  }
}

// -------------------------------------------------------------- aksi utama
async function startStreaming() {
  if (state.running || state.starting) return;
  showError(els.camError, '');
  state.starting = true;
  els.startButton.disabled = true;
  els.startButton.textContent = 'Menyiapkan…';
  try {
    await openCamera();
    if (!state.token) throw new Error('Belum pairing. Masukkan PIN master.');
    overlay('Menyambung ke master…');
    await connectSocket();
    state.running = true;
    state.reconnectAttempts = 0;
    prepareCanvas();
    startLoop();
    startStats();
    requestWakeLock();
    overlay(null);
    paint();
  } catch (err) {
    state.running = false;
    stopLoop();
    stopStats();
    closeCamera();
    overlay('Kamera mati');
    showError(els.camError, err.message || String(err));
    if (/token/i.test(err.message || '')) {
      state.token = '';
      localStorage.removeItem('gigacam.token');
      show(els.camView, false);
      show(els.pairView, true);
      showError(els.pairError, 'PIN berubah, silakan sambungkan ulang.');
    }
  } finally {
    state.starting = false;
    els.startButton.textContent = 'Mulai kirim';
    paint();
  }
}

function stopAll(message) {
  state.running = false;
  stopLoop();
  stopStats();
  closeCamera();
  releaseWakeLock();
  if (state.reconnectTimer) {
    clearTimeout(state.reconnectTimer);
    state.reconnectTimer = null;
  }
  if (state.ws) {
    try {
      state.ws.send(JSON.stringify({ type: 'bye' }));
    } catch (e) {}
    try { state.ws.close(); } catch (e) {}
    state.ws = null;
  }
  state.slot = null;
  overlay('Kamera mati');
  setPill('siap');
  setDot('');
  if (message) showError(els.camError, message);
  paint();
}

function resetPairing() {
  stopAll();
  state.token = '';
  localStorage.removeItem('gigacam.token');
  show(els.camView, false);
  show(els.pairView, true);
  showError(els.pairError, '');
  els.pinInput.value = '';
  els.pinInput.focus();
}

// ------------------------------------------------------------------ events
els.pairButton.addEventListener('click', handlePairClick);
els.pinInput.addEventListener('keydown', (event) => {
  if (event.key === 'Enter') handlePairClick();
});
els.startButton.addEventListener('click', startStreaming);
els.stopButton.addEventListener('click', () => stopAll(''));
els.resetButton.addEventListener('click', resetPairing);

els.facingSelect.addEventListener('change', async () => {
  if (!state.running) {
    paint();
    return;
  }
  try {
    await openCamera();
  } catch (err) {
    showError(els.camError, 'Tidak bisa mengganti kamera: ' + err.message);
  }
});

els.resSelect.addEventListener('change', () => {
  prepareCanvas();
  paint();
});

els.fpsSelect.addEventListener('change', () => {
  if (state.running) startLoop();
});

document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && state.running && !state.wakeLock) {
    requestWakeLock();
  }
});

window.addEventListener('beforeunload', () => {
  if (state.ws) {
    try { state.ws.close(); } catch (e) {}
  }
});

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}

init();
