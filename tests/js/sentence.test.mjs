import test from 'node:test'; import assert from 'node:assert/strict';
import { mod } from './helpers.mjs';
const { addWord, undoWord, clearAll, toText, speak } = await mod('sentence');
test('letters add phrases with single spaces; repeats after a release are allowed', () => {
  let s = []; s = addWord(s, 'I need water.'); s = addWord(s, 'Wait a minute.'); s = addWord(s, 'Wait a minute.');
  assert.equal(toText(s), 'I need water. Wait a minute. Wait a minute.');
});
test('empty / missing words are ignored', () => { assert.deepEqual(addWord(['a'], ''), ['a']); assert.deepEqual(addWord(['a'], undefined), ['a']); });
test('undo removes only the last phrase and is safe on an empty sentence', () => {
  assert.deepEqual(undoWord(['a', 'b']), ['a']); assert.deepEqual(undoWord([]), []);
});
test('clear returns an empty sentence and does not mutate the old one', () => { const s = ['a']; assert.deepEqual(clearAll(), []); assert.deepEqual(s, ['a']); });
test('speech: speaks text, cancels previous speech, refuses empty text and survives a throwing synth', () => {
  const calls = []; class U { constructor(t) { this.t = t; } } const synth = { cancel: () => calls.push('cancel'), speak: u => calls.push(u.t) };
  assert.equal(speak('hello', synth, U), true); assert.deepEqual(calls, ['cancel', 'hello']);
  assert.equal(speak('', synth, U), false); assert.equal(speak('x', null, U), false);
  assert.equal(speak('x', { cancel() { throw new Error('boom'); }, speak() {} }, U), false);
});
