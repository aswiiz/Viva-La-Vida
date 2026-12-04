import { $, LS, toast } from './common.js';
import { createCamera } from './camera.js';
import { BY_ID, IMG } from './signs.js';
import { addWord, undoWord, clearAll, toText, speak } from './sentence.js';

let sentence = [];
const render = () => $('#sentence').textContent = toText(sentence);
const cam = createCamera({
  stage: $('#stage'),
  onState: st => {
    const s = BY_ID[st.stable];
    if (s) $('#detImg').src = IMG(s.id); $('#detImg').hidden = !s; $('#detPh').hidden = !!s;
    $('#detN').textContent = s ? s.n : (st.tracking ? 'Unknown' : '—');
    $('#conf').textContent = Math.round(st.share * 100) + '%';
    $('#confBar').style.width = st.progress * 100 + '%';
  },
  onAccept: s => { if (!s) return; sentence = addWord(sentence, s.w); render(); if (LS.get('vlv_speech', true)) speak(s.w); }
});
$('#enableCam').onclick = () => cam.start();
$('#clearTxt').onclick = $('#clearAll').onclick = () => { sentence = clearAll(); render(); };
$('#undoLast').onclick = () => { sentence = undoWord(sentence); render(); };
$('#speakBtn').onclick = () => speak(toText(sentence)) || toast('Nothing to speak yet');
$('#pauseBtn').onclick = () => {
  if (!cam.running) return cam.start();
  $('#pauseBtn span').textContent = cam.togglePause() ? 'Resume Camera' : 'Pause Camera';
};
render();
