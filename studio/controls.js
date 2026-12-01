const STORAGE_KEY = 'controller-music-controls-v1';
export const DEFAULT_CONTROLS = Object.freeze({ inspector: 0.18, tracks: 0.22, notes: 0.22, arrangement: 0.37, volume: 1 });

export function normalizeControls(raw) {
  const result = { ...DEFAULT_CONTROLS };
  for (const key of Object.keys(result)) {
    const value = raw?.[key];
    if (typeof value === 'number' && Number.isFinite(value)) result[key] = Math.max(0, Math.min(1, value));
  }
  return result;
}

// Keep room for both panes, including when restoring on a smaller window.
export function splitBounds(kind, available) {
  const [minimum, maximum, reserved] = kind === 'inspector' ? [180, 480, 420]
    : kind === 'arrangement' ? [150, Infinity, 230] : [130, 360, 220];
  const max = Math.max(0, Math.min(maximum, available - reserved));
  return { min: Math.min(minimum, max), max };
}

export function splitPixels(kind, fraction, available) {
  const { min, max } = splitBounds(kind, available);
  return Math.round(Math.max(min, Math.min(max, available * fraction)));
}

// One shared output controls every preview voice, including notes already sounding.
export function createPreviewOutput(audio, volume) {
  const node = audio.createGain();
  node.gain.value = Math.max(0, Math.min(1, volume));
  node.connect(audio.destination);
  return {
    node,
    setVolume(value) {
      const now = audio.currentTime;
      node.gain.cancelScheduledValues(now);
      node.gain.setValueAtTime(node.gain.value, now);
      node.gain.linearRampToValueAtTime(Math.max(0, Math.min(1, value)), now + 0.02);
    },
  };
}

export function setupControls({ onVolume, onStorageError }) {
  const $ = id => document.getElementById(id);
  let settings = { ...DEFAULT_CONTROLS };
  try { settings = normalizeControls(JSON.parse(localStorage.getItem(STORAGE_KEY))); } catch { /* Defaults remain usable without storage. */ }
  const main = $('studio-layout'), workspace = $('workspace');
  const tempo = workspace.querySelector('.tempo-panel');
  const specs = [
    { key: 'inspector', handle: $('inspector-splitter'), pane: $('inspector-panel'), axis: 'x', property: '--inspector-width', total: () => main.clientWidth - 6 },
    { key: 'tracks', handle: $('tracks-splitter'), pane: $('track-panel'), axis: 'x', property: '--track-width', total: () => workspace.clientWidth - 6 },
    { key: 'notes', handle: $('notes-splitter'), pane: $('note-panel'), axis: 'x', property: '--note-width', total: () => workspace.clientWidth - 6 },
    { key: 'arrangement', handle: $('arrangement-splitter'), pane: $('arrangement-panel'), axis: 'y', property: '--arrangement-height', total: () => workspace.clientHeight - tempo.offsetHeight - 6 },
  ];
  let drag = null, frame = null;
  function save() {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(settings)); }
    catch { onStorageError?.(); }
  }
  function applyLayout() {
    frame = null;
    for (const spec of specs) {
      const total = Math.max(0, spec.total());
      if (!total) continue;
      const pixels = splitPixels(spec.key, settings[spec.key], total);
      document.documentElement.style.setProperty(spec.property, `${pixels}px`);
      const { min, max } = splitBounds(spec.key, total);
      spec.handle.setAttribute('aria-valuemin', String(Math.round(min)));
      spec.handle.setAttribute('aria-valuemax', String(Math.round(max)));
      spec.handle.setAttribute('aria-valuenow', String(pixels));
      spec.handle.setAttribute('aria-valuetext', `${pixels}px`);
    }
  }
  function queueLayout() { if (frame === null) frame = requestAnimationFrame(applyLayout); }
  function flushLayout() { if (frame !== null) cancelAnimationFrame(frame); applyLayout(); }
  function finishDrag(cancel = false) {
    if (!drag) return;
    const previous = drag;
    drag = null;
    if (cancel) settings[previous.spec.key] = previous.fraction;
    previous.spec.handle.classList.remove('dragging');
    document.body.classList.remove('resizing-panels');
    document.body.style.removeProperty('--resize-cursor');
    if (previous.spec.handle.hasPointerCapture(previous.pointerId)) previous.spec.handle.releasePointerCapture(previous.pointerId);
    flushLayout();
    if (!cancel) save();
  }
  function move(e) {
    if (!drag || e.pointerId !== drag.pointerId) return;
    const coordinate = drag.spec.axis === 'x' ? e.clientX : e.clientY;
    const { min, max } = splitBounds(drag.spec.key, drag.total);
    const pixels = Math.max(min, Math.min(max, drag.pixels + coordinate - drag.coordinate));
    settings[drag.spec.key] = pixels / drag.total;
    queueLayout();
  }
  for (const spec of specs) {
    const handle = spec.handle;
    handle.addEventListener('pointerdown', e => {
      if (e.button !== 0 || !e.isPrimary || drag) return;
      const total = spec.total();
      if (total <= 0) return;
      e.preventDefault();
      handle.focus({ preventScroll: true });
      const rect = spec.pane.getBoundingClientRect();
      drag = { spec, total, pointerId: e.pointerId, coordinate: spec.axis === 'x' ? e.clientX : e.clientY,
        pixels: spec.axis === 'x' ? rect.width : rect.height, fraction: settings[spec.key] };
      handle.setPointerCapture(e.pointerId);
      handle.classList.add('dragging');
      document.body.classList.add('resizing-panels');
      document.body.style.setProperty('--resize-cursor', spec.axis === 'x' ? 'col-resize' : 'row-resize');
    });
    handle.addEventListener('pointermove', move);
    handle.addEventListener('pointerup', e => { if (drag?.pointerId === e.pointerId) { move(e); finishDrag(); } });
    handle.addEventListener('pointercancel', () => finishDrag(true));
    handle.addEventListener('lostpointercapture', () => finishDrag(true));
    handle.addEventListener('dblclick', () => { finishDrag(true); settings[spec.key] = DEFAULT_CONTROLS[spec.key]; flushLayout(); save(); });
    handle.addEventListener('keydown', e => {
      const negative = spec.axis === 'x' ? 'ArrowLeft' : 'ArrowUp';
      const positive = spec.axis === 'x' ? 'ArrowRight' : 'ArrowDown';
      if (![negative, positive, 'Home', 'End', 'Enter'].includes(e.key)) return;
      e.preventDefault();
      const total = spec.total();
      if (total <= 0) return;
      const { min, max } = splitBounds(spec.key, total);
      const current = splitPixels(spec.key, settings[spec.key], total);
      const next = e.key === 'Home' ? min : e.key === 'End' ? max : current + (e.key === negative ? -1 : 1) * (e.shiftKey ? 30 : 10);
      settings[spec.key] = e.key === 'Enter' ? DEFAULT_CONTROLS[spec.key] : Math.max(min, Math.min(max, next)) / total;
      flushLayout(); save();
    });
  }
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && drag) { e.preventDefault(); finishDrag(true); } });
  window.addEventListener('blur', () => finishDrag(true));
  window.addEventListener('resize', () => { finishDrag(true); queueLayout(); });
  const observer = new ResizeObserver(queueLayout);
  observer.observe(main); observer.observe(workspace); observer.observe(tempo);

  const volume = $('preview-volume'), output = $('preview-volume-value');
  function applyVolume() {
    volume.value = String(Math.round(settings.volume * 100));
    output.value = settings.volume === 0 ? 'ミュート' : `${Math.round(settings.volume * 100)}%`;
    volume.setAttribute('aria-valuetext', output.value);
    onVolume(settings.volume);
  }
  volume.addEventListener('input', () => { settings.volume = Math.max(0, Math.min(1, Number(volume.value) / 100)); applyVolume(); });
  volume.addEventListener('change', save);
  window.addEventListener('pagehide', save);
  applyLayout(); applyVolume();
  return { getVolume: () => settings.volume };
}
