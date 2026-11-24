// Records real hand-landmark samples (numbers only) to train the model on this device (or for ml/train_viva19.py). Not linked from the menu: open /collect/.
import { $, LS, toast } from './common.js';
import { createCamera } from './camera.js';
import { SIGNS, BY_ID } from './signs.js';
import { vectorOf, mlp } from './model.js';
import { cloneNet, netToJSON, fineTune, accuracy, splitTakes, toSamples, replaySamples } from './train.js';

const KEY = 'vlv_collect', PER_TAKE = 40;
const CLASSES = [...SIGNS.filter(s => !s.two).map(s => ({ id: s.id, e: s.e, n: s.n, how: s.how })),
  { id: 'none', e: '🚫', n: 'None (not a sign)', how: 'Relaxed hand, half-formed signs, hands in transition, random gestures, hand turned the wrong way.' }];
let sel = CLASSES[0].id, busy = false, training = false, latest = null, data = LS.get(KEY, []).filter(r => r.v?.length === 84);   // samples from the old 40-number model are dropped
const cam = createCamera({ stage: $('#stage'), onHands: (hands, W, H) => {
    latest = hands.length === 1 ? { lm: hands[0].lm, W, H } : null;
    const p = latest && mlp.ready ? mlp.predict(latest.lm, W, H) : null;
    $('#liveTest').textContent = p ? `${p.label}  ${Math.round(p.p * 100)}%` : '—';
  } });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const count = id => data.filter(d => d.label === id).length;

function render() {
  const c = CLASSES.find(x => x.id === sel);
  $('#selE').textContent = c.e; $('#selN').textContent = c.n; $('#selHow').textContent = c.how; $('#selC').textContent = count(sel);
  $('#tiles').innerHTML = CLASSES.map(x => `<button class="sc tile${x.id === sel ? ' sel' : ''}" data-id="${x.id}" style="text-align:left;width:100%${x.id === sel ? ';border-color:var(--g)' : ''}"><span class="em">${x.e}</span><div><b>${x.n}</b><span class="m" style="color:var(--mut)">${count(x.id)} samples</span></div></button>`).join('');
  document.querySelectorAll('.tile').forEach(b => b.onclick = () => { sel = b.dataset.id; render(); });
}
async function record() {
  if (!cam.running) return toast('Enable the camera first');
  if (!$('#person').value.trim()) return toast('Enter your name / ID first');
  if (busy) return; busy = true; const btn = $('#recBtn'), person = $('#person').value.trim();
  for (let n = 3; n > 0; n--) { btn.lastChild.textContent = ` Get ready… ${n}`; await sleep(1000); }
  let got = 0; const t0 = performance.now(), take = `${sel}@${Date.now()}`;   // one take = one pose held for 40 frames
  while (got < PER_TAKE && performance.now() - t0 < 15000) {
    if (latest) { data.push({ label: sel, person, take, v: Array.from(vectorOf(latest.lm, latest.W, latest.H), x => +x.toFixed(4)) }); got++; }
    btn.lastChild.textContent = ` Recording ${got}/${PER_TAKE}`; await sleep(120);
  }
  if (!LS.set(KEY, data)) toast('Browser storage is full — export, then delete.');
  busy = false; btn.lastChild.textContent = ' Record 40 samples';
  toast(got < PER_TAKE ? `Only ${got} samples — keep ONE hand in view` : `Recorded ${got} samples`); render();
}
$('#startC').onclick = async () => { await cam.start(); showModel(); }; $('#recBtn').onclick = record;
$('#exportBtn').onclick = () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify({ version: 1, samples: data })], { type: 'application/json' })); a.download = `vivalavida-real-samples-${Date.now()}.json`; a.click(); };
$('#clearBtn').onclick = () => { if (confirm('Delete all recorded samples from this browser?')) { data = []; LS.set(KEY, data); render(); } };

function showModel() {
  const i = mlp.deviceInfo();
  $('#modelNote').textContent = !mlp.ready ? 'not loaded' : mlp.source === 'device' ? `yours${i?.after != null ? ' · ' + Math.round(i.after * 100) + '%' : ''}` : 'default';
}
const say = t => { $('#trainMsg').textContent = t; };
const pct = x => Math.round(x * 100) + '%';
async function trainHere() {
  if (training) return;
  if (data.length < 100) return toast('Record more samples first (at least ~100, ideally 3 takes of every sign)');
  training = true; const btn = $('#trainBtn');
  try {
    say('Loading default model…'); await mlp.load(document.body.dataset.modelUrl);
    if (!mlp.base) throw new Error('default model not available');
    const classes = mlp.base.classes, replay = replaySamples(await (await fetch(document.body.dataset.replayUrl)).json());
    const base = cloneNet(mlp.base), { train, val } = splitTakes(data);
    const valS = toSamples(val, classes, { weight: 1, mirror: false });
    const before = accuracy(base, valS);
    const prog = (label) => (ep, n, loss) => { btn.lastChild.textContent = ` ${label} ${ep}/${n}`; say(`${label}… epoch ${ep}/${n}, loss ${loss.toFixed(3)}`); };
    let after = null;
    if (valS.length >= 40) {
      const tuned = await fineTune(base, [...toSamples(train, classes), ...replay], { epochs: 12, onProgress: prog('Checking') });
      after = accuracy(tuned, valS);
      if (after < before) { say(`Not adopted: on takes it had not seen, the default model scored ${pct(before)} and the retrained one ${pct(after)}. Record more takes (both hands, varied distance) and try again.`); return; }
    }
    const final = await fineTune(base, [...toSamples(data, classes), ...replay], { epochs: 12, onProgress: prog('Training') });
    const ok = mlp.saveDevice(netToJSON(final), { samples: data.length, before, after, at: Date.now() });
    say(ok ? (after == null ? 'Saved and in use. Not verified: record every sign in at least 2 takes so I can test on a take it has not seen.'
      : `Saved and in use. On takes it had not seen: default ${pct(before)} → yours ${pct(after)}.`) : 'Trained, but the browser storage is full, so it could not be saved. Export or delete samples first.');
  } catch (e) { console.error(e); say('Training failed: ' + e.message); }
  finally { training = false; btn.lastChild.textContent = ' Train on my recordings'; showModel(); }
}
$('#trainBtn').onclick = trainHere;
$('#resetModelBtn').onclick = () => { mlp.clearDevice(); say('Using the default model again.'); showModel(); };
render(); showModel();
