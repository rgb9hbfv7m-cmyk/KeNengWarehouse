/* Warehouse V2.8 local QR detector worker.
 * No CDN, imports, external requests, or third-party runtime assets.
 * Native BarcodeDetector is used only when the browser exposes QR support in workers.
 */
'use strict';
let detector = null;
let running = false;

async function init() {
  try {
    if (typeof self.BarcodeDetector === 'function' &&
        typeof self.BarcodeDetector.getSupportedFormats === 'function') {
      const formats = await self.BarcodeDetector.getSupportedFormats();
      if (formats.includes('qr_code')) {
        detector = new self.BarcodeDetector({ formats: ['qr_code'] });
        self.postMessage({ type: 'ready', native: true, engine: 'BarcodeDetector' });
        return;
      }
    }
  } catch (_) {
    detector = null;
  }
  self.postMessage({ type: 'ready', native: false, engine: 'local-server-fallback' });
}

self.onmessage = async (event) => {
  const message = event.data || {};
  if (message.type === 'init') {
    await init();
    return;
  }
  if (message.type !== 'frame' || !message.bitmap || running) {
    if (message.bitmap && typeof message.bitmap.close === 'function') message.bitmap.close();
    return;
  }
  const bitmap = message.bitmap;
  if (!detector) {
    if (typeof bitmap.close === 'function') bitmap.close();
    return;
  }
  running = true;
  const started = performance.now();
  let decoded = false;
  try {
    const results = await detector.detect(bitmap);
    const found = Array.isArray(results) ? results.find(item => item && item.format === 'qr_code' && typeof item.rawValue === 'string' && item.rawValue.trim()) : null;
    if (found) {
      decoded = true;
      self.postMessage({
        type: 'decoded',
        text: found.rawValue.trim(),
        elapsed: Math.round(performance.now() - started),
        cornerPoints: found.cornerPoints || null
      });
    }
  } catch (error) {
    detector = null;
    self.postMessage({ type: 'frame-error', fatal: true, message: String(error && error.message || error) });
  } finally {
    if (typeof bitmap.close === 'function') bitmap.close();
    running = false;
    if (!decoded && detector) self.postMessage({ type: 'frame-done' });
  }
};
