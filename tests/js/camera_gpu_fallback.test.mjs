import test from 'node:test'; import assert from 'node:assert/strict'; import { mod, mediapipe, installModel, fakeDom } from './helpers.mjs';
test('GPU delegate failure falls back to CPU and the camera still starts', async () => {
  const env = fakeDom(); installModel(); mediapipe.failGpu = true; mediapipe.delegates = [];
  const { createCamera } = await mod('camera'); const cam = createCamera({ stage: env.mk('stage') }); await cam.start();
  assert.deepEqual(mediapipe.delegates, ['GPU', 'CPU']); assert.equal(cam.running, true);
});
