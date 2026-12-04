import test from 'node:test'; import assert from 'node:assert/strict'; import { mod, fakeDom } from './helpers.mjs';
test('letter model that cannot be loaded -> clear message, webcam is never opened', async () => {
  const env = fakeDom(); globalThis.fetch = async () => { throw new Error('404'); }; let asked = 0;
  Object.defineProperty(globalThis, 'navigator', { value: { mediaDevices: { getUserMedia: async () => { asked++; } } }, configurable: true });
  const { createCamera } = await mod('camera'); const cam = createCamera({ stage: env.mk('stage') }); await cam.start();
  assert.match(env.els['#toast'].textContent, /model failed to load/i); assert.equal(asked, 0); assert.equal(cam.running, false);
});
