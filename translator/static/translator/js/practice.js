import { $, toast } from './common.js';
import { createCamera } from './camera.js';
import { SIGNS, IMG } from './signs.js';
import { initialLearned, markLearned, markSkipped } from './progress.js';

let idx = 0, correct = 0, learned = new Set(initialLearned());
function render() {
  const s = SIGNS[idx];
  $('#pImg').src = IMG(s.id); $('#pImg').alt = s.n;
  $('#pName').textContent = s.n; $('#pMean').textContent = s.m;
  $('#pHow').textContent = s.how;
  $('#pStat').textContent = `${correct} correct · ${learned.size}/${SIGNS.length} learned`; $('#pbar').style.width = '0';
  $('#pSet').innerHTML = SIGNS.map((x, i) =>
    `<span class="chip ${i === idx ? 'on' : learned.has(x.id) ? 'ok' : ''}"><img src="${IMG(x.id)}" alt="">${x.n}</span>`).join('');
}
const cam = createCamera({
  stage: $('#stage'),
  onState: st => { $('#pbar').style.width = st.progress * 100 + '%'; },
  onAccept: async s => {
    if (s.id !== SIGNS[idx].id) return toast(`That was ${s.n}`);
    correct++; learned.add(s.id); toast(`Correct! ${s.n}: ${s.m}`);
    idx = (idx + 1) % SIGNS.length; render();
    const saved = await markLearned(s.id); if (saved) { learned = new Set(saved); render(); }
  }
});
$('#startP').onclick = () => cam.start();
$('#skipP').onclick = () => { const skippedId = SIGNS[idx].id; idx = (idx + 1) % SIGNS.length; render(); cam.resetEngine(); markSkipped(skippedId); };
$('#resetP').onclick = () => { idx = 0; correct = 0; render(); cam.resetEngine(); };
render();
