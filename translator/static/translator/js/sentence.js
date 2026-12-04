// Sentence builder + speech, kept free of DOM code so it can be unit-tested.
export const addWord = (list, word) => (word ? [...list, word] : list);
export const undoWord = list => list.slice(0, -1);          // backspace: remove the last phrase
export const clearAll = () => [];
export const toText = list => list.join(' ');
export function speak(text, synth = globalThis.speechSynthesis, Utterance = globalThis.SpeechSynthesisUtterance) {
  if (!text || !synth || !Utterance) return false;
  try { synth.cancel(); synth.speak(new Utterance(text)); return true; } catch { return false; }
}
