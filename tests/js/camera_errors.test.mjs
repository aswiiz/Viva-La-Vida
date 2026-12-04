import test from 'node:test'; import assert from 'node:assert/strict';
import { mod, mediapipe, installModel, fakeDom } from './helpers.mjs';
const toastText = env => env.els['#toast']?.textContent || '';
const throwing = (name, msg = 'x') => ({ mediaDevices: { getUserMedia: async () => { throw Object.assign(new Error(msg), { name }); } } });

test('permission denied -> tells the user to allow the camera', async () => {
  const env = fakeDom(); installModel(); const { createCamera } = await mod('camera'); const cam = createCamera({ stage: env.mk('stage') });
  Object.defineProperty(globalThis, 'navigator', { value: throwing('NotAllowedError'), configurable: true });
  await cam.start(); assert.match(toastText(env), /permission/i); assert.equal(cam.running, false);
});
test('insecure (LAN/http) context -> tells the user to use localhost or HTTPS', async () => {
  const env = fakeDom({ secure: false }); installModel(); const { createCamera } = await mod('camera'); const cam = createCamera({ stage: env.mk('stage') });
  Object.defineProperty(globalThis, 'navigator', { value: throwing('TypeError'), configurable: true });
  await cam.start(); assert.match(toastText(env), /localhost|127\.0\.0\.1/);
});
test('no camera / busy camera have their own messages', async () => {
  for (const [name, re] of [['NotFoundError', /no camera/i], ['NotReadableError', /another app/i]]) {
    const env = fakeDom(); installModel(); const { createCamera } = await mod('camera'); const cam = createCamera({ stage: env.mk('stage') });
    Object.defineProperty(globalThis, 'navigator', { value: throwing(name), configurable: true });
    await cam.start(); assert.match(toastText(env), re, name);
  }
});
