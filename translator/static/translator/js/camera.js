// Camera + Google AI Edge MediaPipe GestureRecognizer (hand landmarks for up to 2 hands + Google's gesture classifier
// trained on real hands) + our gesture engine. All local.
// MediaPipe is imported dynamically inside loadModel() so the page loads even before the CDN responds.
import { GestureEngine } from './engine.js';
import { mlp } from './model.js';
import { BY_ID } from './signs.js';
import { $, toast } from './common.js';

const WASM = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm';
const MODEL = 'https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task';

// These are populated by the dynamic import inside loadModel().
let GestureRecognizer, FilesetResolver, DrawingUtils, CONNECTIONS;
let landmarker = null;
let activeDelegate = 'GPU';
const QS = new URLSearchParams(location.search);
const DEBUG = QS.has('debug');   // ?debug=1 shows live readings; ?nogoogle=1 ignores Google's classifier; ?cpu=1 uses CPU delegate

async function loadModel() {
  if (landmarker) return;
  toast('Loading hand model… (may take 10–30 s on first use)');
  // Dynamic import so the page loads even if CDN is slow or unreachable at page-load time.
  if (!GestureRecognizer) {
    const m = await import('https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs');
    GestureRecognizer = m.GestureRecognizer;
    FilesetResolver    = m.FilesetResolver;
    DrawingUtils       = m.DrawingUtils;
    CONNECTIONS        = m.GestureRecognizer.HAND_CONNECTIONS;
  }
  const fs = await FilesetResolver.forVisionTasks(WASM);
  const opts = d => ({
    baseOptions: { modelAssetPath: MODEL, delegate: d },
    runningMode: 'VIDEO',
    numHands: 2,
    minHandDetectionConfidence: 0.35,   // lower threshold prevents hand loss on tilt/angles
    minHandPresenceConfidence: 0.35,
    minTrackingConfidence: 0.35
  });

  const wantCpu = QS.has('cpu') || QS.get('delegate') === 'CPU';
  if (wantCpu) {
    landmarker = await GestureRecognizer.createFromOptions(fs, opts('CPU'));
    activeDelegate = 'CPU';
  } else {
    try {
      landmarker = await GestureRecognizer.createFromOptions(fs, opts('GPU'));
      activeDelegate = 'GPU';
    } catch {
      landmarker = await GestureRecognizer.createFromOptions(fs, opts('CPU'));
      activeDelegate = 'CPU';
    }
  }
}

export function createCamera({ stage, onState, onAccept, onHands }) {
  const canvas = $('canvas', stage), ctx = canvas.getContext('2d'), ph = $('.ph', stage), badge = $('.cd', stage);
  const video = document.createElement('video'); video.playsInline = true; video.muted = true;
  const buf = document.createElement('canvas'), bctx = buf.getContext('2d');
  let drawingUtils = null; // created after dynamic import in loadModel()
  const engine = new GestureEngine();
  let stream = null, running = false, paused = false, lastVT = -1, prev = [];
  // Fast, responsive exponential smoothing (0.82 current + 0.18 previous) reduces jitter without lagging fingers
  const ema = (prv, cur) => prv ? cur.map((p, i) => ({ x: prv[i].x + 0.82 * (p.x - prv[i].x), y: prv[i].y + 0.82 * (p.y - prv[i].y), z: (prv[i].z || 0) + 0.82 * ((p.z || 0) - (prv[i].z || 0)) })) : cur.map(p => ({ ...p }));

  function frame() {
    if (!running) return;
    if (!paused && video.readyState >= 2 && video.currentTime !== lastVT) {
      lastVT = video.currentTime;
      // Pass video directly to MediaPipe for native camera resolution and best accuracy
      const res = landmarker.recognizeForVideo(video, performance.now());

      // Mirror onto visible canvas for natural selfie preview
      ctx.save();
      ctx.translate(canvas.width, 0);
      ctx.scale(-1, 1);
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

      let rawHands = (res.landmarks || []).map((lm, i) => {
        const c = res.gestures?.[i]?.[0];
        return {
          lm,
          wl: res.worldLandmarks?.[i],
          handedness: (res.handedness || res.handednesses)?.[i]?.[0],
          g: c && !QS.has('nogoogle') ? { name: c.categoryName, score: c.score } : null
        };
      });

      // Draw skeleton inside mirrored context so it matches the mirrored preview
      const u = canvas.width / 640;
      if (rawHands.length && CONNECTIONS) {
        if (!drawingUtils) drawingUtils = new DrawingUtils(ctx);
        for (const h of rawHands) {
          drawingUtils.drawConnectors(h.lm, CONNECTIONS, { color: '#00FF00', lineWidth: 5 * u });
          drawingUtils.drawLandmarks(h.lm, { color: '#FF0000', lineWidth: 2 * u });
        }
      }
      ctx.restore();

      // Convert landmarks to mirrored screen coordinates (1 - x) for the gesture engine & model.
      // Keep 3D world landmarks (wl) anatomically intact without flipping coordinate system.
      let hands = rawHands.map(h => ({
        lm: h.lm.map(p => ({ x: 1 - p.x, y: p.y, z: p.z })),
        wl: h.wl ? h.wl.map(p => ({ x: p.x, y: p.y, z: p.z })) : null,
        g: h.g
      })).sort((a, b) => a.lm[0].x - b.lm[0].x);

      if (prev.length !== hands.length) prev = [];
      hands = hands.map((h, i) => {
        const lm = prev[i]?.lm ? ema(prev[i].lm, h.lm) : ema(null, h.lm);
        const wl = h.wl ? ema(prev[i]?.wl, h.wl) : null;
        prev[i] = { lm, wl };
        return { lm, wl, g: h.g };
      });

      onHands?.(hands, canvas.width, canvas.height);
      const st = engine.update(performance.now(), { hands, W: canvas.width, H: canvas.height });
      if (DEBUG && st.dbg) {
        ctx.font = '13px monospace';
        const lines = [`[Backend: ${activeDelegate}]`, ...st.dbg];
        lines.forEach((l, i) => {
          ctx.fillStyle = '#000a';
          ctx.fillRect(4, 6 + i * 18, ctx.measureText(l).width + 8, 17);
          ctx.fillStyle = '#fff';
          ctx.fillText(l, 8, 19 + i * 18);
        });
      }
      let t = '';
      if (st.tracking) {
        if (st.blocked) t = 'Release to repeat';
        else if (st.stable) t = `Hold ${(st.remain / 1000).toFixed(1)}s`;
      }
      badge.textContent = t;
      badge.classList.toggle('hidden', !t);
      onState?.(st);
      if (st.accepted) onAccept?.(BY_ID[st.accepted]);
    }
    requestAnimationFrame(frame);
  }
  return {
    get running() { return running; }, get paused() { return paused; },
    async start() {
      const btn = document.getElementById('enableCam');
      if (btn) { btn.disabled = true; btn.textContent = 'Loading…'; }
      try {
        await Promise.all([loadModel(), mlp.load(document.body.dataset.modelUrl)]);
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
        video.srcObject = stream;
        await video.play();

        // Ensure real camera dimensions are loaded to prevent aspect-ratio stretching
        if (!video.videoWidth) {
          await new Promise(r => {
            video.onloadedmetadata = () => r();
            setTimeout(r, 600);
          });
        }
        const vw = video.videoWidth || 640, vh = video.videoHeight || 480, k = Math.min(1, 640 / vw);
        buf.width = canvas.width = Math.round(vw * k);
        buf.height = canvas.height = Math.round(vh * k);
        stage.style.aspectRatio = `${vw} / ${vh}`;
        running = true; paused = false; lastVT = -1; prev = []; engine.reset(); ph.classList.add('hidden'); frame();
        if (btn) { btn.disabled = false; btn.textContent = 'Disable camera'; }
      } catch (e) { console.error(e); toast('Could not start (camera/model). Needs HTTPS or localhost + internet.');
        if (btn) { btn.disabled = false; btn.textContent = 'Enable camera'; }
      }
    },
    togglePause() { paused = !paused; engine.reset(); return paused; },
    resetEngine() { engine.reset(); },
    stop() { running = false; stream?.getTracks().forEach(t => t.stop()); ph.classList.remove('hidden'); engine.reset(); }
  };
}
