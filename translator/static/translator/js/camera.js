// Camera + Google AI Edge MediaPipe GestureRecognizer (21 landmarks per hand + Google's own gesture label; falls back to HandLandmarker) + our letter model. All local.
import { GestureRecognizer, HandLandmarker, FilesetResolver } from 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs';
import { GestureEngine } from './engine.js';
import { mlp } from './model.js';
import { drawHand } from './overlay.js';
import { BY_ID } from './signs.js';
import { $, toast } from './common.js';

const WASM = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm';
const MODEL = 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task';
// The 21 landmarks MediaPipe returns are drawn unmodified (overlay.js), with the library's HAND_CONNECTIONS and one colour per finger.
const GR_MODEL = 'https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task';
const CONNECTIONS = HandLandmarker.HAND_CONNECTIONS;
let landmarker = null, detect = null;
const QS = new URLSearchParams(location.search);
const DEBUG = QS.has('debug');   // ?debug=1 shows live readings; ?nogoogle=1 ignores Google's classifier (rules + trained model only)   // add ?debug=1 to the URL to see live readings
async function loadModel() {
  if (landmarker) return;
  toast('Loading hand model…');
  const fs = await FilesetResolver.forVisionTasks(WASM);
  // numHands 2: the S sign (two raised hands) needs both hands; single-hand letters use the larger hand.
  // Confidences are a little permissive (0.4) so the second hand of the two-hand sign is not dropped.
  const opts = (url, d) => ({ baseOptions: { modelAssetPath: url, delegate: d }, runningMode: 'VIDEO', numHands: 2,
    minHandDetectionConfidence: 0.4, minHandPresenceConfidence: 0.4, minTrackingConfidence: 0.4 });
  // Preferred: GestureRecognizer (same hand landmarker inside + Google's canned gesture classifier). Fallback: plain HandLandmarker. GPU first, then CPU.
  let lastErr = null;
  for (const [Cls, url, call] of [[GestureRecognizer, GR_MODEL, 'recognizeForVideo'], [HandLandmarker, MODEL, 'detectForVideo']]) {
    for (const d of ['GPU', 'CPU']) {
      try { landmarker = await Cls.createFromOptions(fs, opts(url, d)); detect = (b, t) => landmarker[call](b, t); return; } catch (e) { lastErr = e; }
    }
  }
  throw lastErr;
}

export function createCamera({ stage, onState, onAccept, onHands }) {
  const canvas = $('canvas', stage), ctx = canvas.getContext('2d'), ph = $('.ph', stage), badge = $('.cd', stage);
  const video = document.createElement('video'); video.playsInline = true; video.muted = true;
  const buf = document.createElement('canvas'), bctx = buf.getContext('2d');
  const engine = new GestureEngine();
  let stream = null, running = false, paused = false, lastVT = -1, prev = [];
  // light exponential smoothing per hand slot (hands are ordered left -> right) removes jitter
  const ema = (prv, cur) => prv ? cur.map((p, i) => ({ x: prv[i].x + 0.6 * (p.x - prv[i].x), y: prv[i].y + 0.6 * (p.y - prv[i].y), z: (prv[i].z || 0) + 0.6 * ((p.z || 0) - (prv[i].z || 0)) })) : cur.map(p => ({ ...p }));

  function frame() {
    if (!running) return;
    if (!paused && video.readyState >= 2 && video.currentTime !== lastVT) {
      lastVT = video.currentTime;
      bctx.save(); bctx.translate(buf.width, 0); bctx.scale(-1, 1); bctx.drawImage(video, 0, 0, buf.width, buf.height); bctx.restore(); // one mirror convention
      const res = detect(buf, performance.now());
      ctx.drawImage(buf, 0, 0, canvas.width, canvas.height);
      let hands = (res.landmarks || []).map((lm, i) => { return { lm, wl: res.worldLandmarks?.[i], score: (res.handedness || res.handednesses)?.[i]?.[0]?.score, g: res.gestures?.[i]?.[0] ? { categoryName: res.gestures[i][0].categoryName, score: res.gestures[i][0].score } : null }; }).filter(h => h.score === undefined || h.score >= 0.3).sort((a, b) => a.lm[0].x - b.lm[0].x);
      const raw = hands.map(h => h.lm);   // exactly what MediaPipe returned, drawn as-is
      if (prev.length !== hands.length) prev = [];
      hands = hands.map((h, i) => { const lm = prev[i]?.lm ? ema(prev[i].lm, h.lm) : ema(null, h.lm); const wl = h.wl ? ema(prev[i]?.wl, h.wl) : null; prev[i] = { lm, wl }; return { lm, wl, g: h.g, score: h.score }; });
      const u = canvas.width / 640;
      for (const lm of raw) drawHand(ctx, lm, CONNECTIONS, canvas.width, canvas.height, u);
      onHands?.(hands, buf.width, buf.height);
      const st = engine.update(performance.now(), { hands, W: buf.width, H: buf.height });
      if (DEBUG && st.dbg) { ctx.font = '13px monospace'; st.dbg.forEach((l, i) => { ctx.fillStyle = '#000a'; ctx.fillRect(4, 6 + i * 18, ctx.measureText(l).width + 8, 17); ctx.fillStyle = '#fff'; ctx.fillText(l, 8, 19 + i * 18); }); }
      let t = '';
      if (st.tracking) { if (st.blocked) t = 'Release to repeat'; else if (st.stable) t = `Hold ${(st.remain / 1000).toFixed(1)}s`; }
      badge.textContent = t; badge.classList.toggle('hidden', !t);
      onState?.(st);
      if (st.accepted) onAccept?.(BY_ID[st.accepted]);
    }
    requestAnimationFrame(frame);
  }
  addEventListener('pagehide', () => { running = false; stream?.getTracks().forEach(t => t.stop()); });   // free the webcam when the tab is closed / navigated away
  return {
    get running() { return running; }, get paused() { return paused; },
    async start() {
      if (running) return;
      try {
        await Promise.all([loadModel(), mlp.load(document.body.dataset.modelUrl)]);
        if (!mlp.ready) { toast('Letter model failed to load - check the browser console / static files.'); return; }
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
        video.srcObject = stream; await video.play();
        const vw = video.videoWidth || 640, vh = video.videoHeight || 480, k = Math.min(1, 640 / vw);   // cap work size: keeps the frame rate up on slow laptops
        buf.width = canvas.width = Math.round(vw * k); buf.height = canvas.height = Math.round(vh * k);
        stage.style.aspectRatio = `${vw} / ${vh}`;
        running = true; paused = false; lastVT = -1; prev = []; engine.reset(); ph.classList.add('hidden'); frame();
      } catch (e) {
        console.error(e);
        const why = !window.isSecureContext ? 'open the site at http://127.0.0.1:8000 or localhost (or HTTPS), not a LAN address'
          : e?.name === 'NotAllowedError' ? 'camera permission was blocked - allow it in the browser address bar'
          : e?.name === 'NotFoundError' ? 'no camera found'
          : e?.name === 'NotReadableError' ? 'the camera is used by another app'
          : 'the MediaPipe files need an internet connection (cdn.jsdelivr.net, storage.googleapis.com)';
        toast(`Could not start: ${why}. (${e?.name || 'Error'}: ${e?.message || ''})`.slice(0, 220), 8000);
      }
    },
    togglePause() { paused = !paused; engine.reset(); return paused; },
    resetEngine() { engine.reset(); },
    stop() { running = false; stream?.getTracks().forEach(t => t.stop()); stream = null; video.srcObject = null; ph.classList.remove('hidden'); engine.reset(); }
  };
}
