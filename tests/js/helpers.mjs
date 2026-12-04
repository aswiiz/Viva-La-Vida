// Loads the real browser modules in Node: copies translator/static/translator/js to a temp dir, rewrites '.js' imports to '.mjs',
// replaces the MediaPipe CDN import with a controllable stub, and installs a minimal fake DOM.
import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import { pathToFileURL, fileURLToPath } from 'node:url';
const HERE = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(HERE, '..', '..');
export const JS_DIR = path.join(ROOT, 'translator/static/translator/js');
export const MODEL_PATH = path.join(ROOT, 'translator/static/translator/model/letters_lm.json');
export const mediapipe = { options: null, frames: [], detectCalls: 0, failGpu: false, delegates: [] };   // tests drive this

let tmp = null;
export function loadModules() {
  if (tmp) return tmp;
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vlv-js-'));
  for (const f of fs.readdirSync(JS_DIR)) {
    let s = fs.readFileSync(path.join(JS_DIR, f), 'utf8')
      .replace(/from 'https:\/\/cdn\.jsdelivr\.net[^']*'/, "from './mp-stub.mjs'")
      .replace(/from '(\.\/[\w-]+)\.js'/g, "from '$1.mjs'");
    fs.writeFileSync(path.join(tmp, f.replace(/\.js$/, '.mjs')), s);
  }
  fs.writeFileSync(path.join(tmp, 'mp-stub.mjs'), `
    import { mediapipe } from '${pathToFileURL(path.join(HERE, 'helpers.mjs')).href}';
    export class FilesetResolver { static async forVisionTasks() { return {}; } }
    export class DrawingUtils { constructor() {} drawConnectors() {} drawLandmarks() {} }
    export class GestureRecognizer {
      static HAND_CONNECTIONS = [];
      static async createFromOptions(fs, opts) { mediapipe.delegates.push(opts.baseOptions.delegate); mediapipe.kind = 'gesture'; if (mediapipe.failGesture || (mediapipe.failGpu && opts.baseOptions.delegate === 'GPU')) throw new Error('no WebGL'); mediapipe.options = opts; return new GestureRecognizer(); }
      recognizeForVideo() { mediapipe.detectCalls++; const f = mediapipe.frames.shift() || { landmarks: [] }; return f; }
    }
    export class HandLandmarker {
      static HAND_CONNECTIONS = [];
      static async createFromOptions(fs, opts) { mediapipe.delegates.push(opts.baseOptions.delegate); if (mediapipe.failGpu && opts.baseOptions.delegate === 'GPU') throw new Error('no WebGL'); mediapipe.kind = 'hand'; mediapipe.options = opts; return new HandLandmarker(); }
      detectForVideo() { mediapipe.detectCalls++; const f = mediapipe.frames.shift() || { landmarks: [] }; return f; }
    }`);
  return tmp;
}
export const mod = name => import(pathToFileURL(path.join(loadModules(), name + '.mjs')).href);

export function installModel() {                 // makes mlp.load() read the real exported JSON
  const data = JSON.parse(fs.readFileSync(MODEL_PATH, 'utf8'));
  globalThis.fetch = async () => ({ json: async () => data, ok: true });
  return data;
}
export function fakeDom({ secure = true } = {}) {
  const els = {};
  const mk = (id) => els[id] ??= { id, style: {}, dataset: {}, textContent: '', hidden: false, children: [],
    classList: { _s: new Set(), add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); }, toggle(c, on) { on ? this._s.add(c) : this._s.delete(c); }, contains(c) { return this._s.has(c); } },
    getContext: () => ctx, querySelector: (s) => mk(id + '>' + s), addEventListener() {}, appendChild() {}, set onclick(f) { this._click = f; }, get onclick() { return this._click; } };
  const ctx = new Proxy({}, { get: (t, k) => k === 'measureText' ? () => ({ width: 10 }) : (t[k] ?? (() => {})), set: (t, k, v) => (t[k] = v, true) });
  const video = { readyState: 4, currentTime: 0, videoWidth: 640, videoHeight: 480, playsInline: false, muted: false, srcObject: null, async play() {} };
  const stream = { stopped: 0, getTracks() { return [{ stop: () => { stream.stopped++; } }]; } };
  globalThis.document = { body: { dataset: { modelUrl: '/m.json', csrf: 'tok', auth: '1', progressUrl: '/api/progress/', signsUrl: '/static/s/' } },
    querySelector: (s) => mk(s), querySelectorAll: () => [], getElementById: (s) => mk('#' + s),
    createElement: (t) => t === 'video' ? video : { width: 640, height: 480, getContext: () => ctx } };
  globalThis.window = globalThis; Object.defineProperty(globalThis, 'isSecureContext', { value: secure, configurable: true });
  const store = {}; globalThis.localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); } };
  const listeners = {}; globalThis.addEventListener = (n, f) => { (listeners[n] ||= []).push(f); };
  globalThis.location = { search: '' };
  Object.defineProperty(globalThis, 'navigator', { value: { mediaDevices: { getUserMedia: async () => stream } }, configurable: true });
  const raf = { cb: null }; globalThis.requestAnimationFrame = f => { raf.cb = f; return 1; };
  const clock = { t: 1000 }; globalThis.performance = { now: () => clock.t };
  globalThis.URLSearchParams = URLSearchParams;
  return { els, video, stream, raf, clock, mk, listeners };
}
