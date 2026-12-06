/* Read metadata locally; never upload a photo to extract its date or GPS. */
(function (root) {
  'use strict';
  function captureDate(value, today) {
    // Keep the camera's calendar date. Converting to UTC can move it a day.
    if (typeof value !== 'string') return null;
    const match = /^(\d{4})[:-](\d{2})[:-](\d{2})(?:[ T]|$)/.exec(value);
    if (!match) return null;
    const [, y, m, d] = match;
    const date = `${y}-${m}-${d}`, check = new Date(`${date}T12:00:00Z`);
    if (!Number(y) || !Number.isFinite(check.getTime()) || check.toISOString().slice(0, 10) !== date || date > today) return null;
    return date;
  }
  function normalize(tags, today) {
    const photographedOn = captureDate(tags?.DateTimeOriginal, today) || captureDate(tags?.CreateDate, today);
    const lat = tags?.latitude, lon = tags?.longitude;
    const coordinateOverride = Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180
      ? {lat, lon, source: 'exif'} : null;
    return {photographedOn, coordinateOverride};
  }
  async function read(file, today) {
    let timer;
    try {
      if (!root.exifr) throw new Error('Metadata reader unavailable');
      const tags = await Promise.race([
        file.arrayBuffer().then(buffer => root.exifr.parse(buffer, {
          reviveValues: false, ifd1: false, xmp: false, icc: false, iptc: false,
          pick: ['DateTimeOriginal', 'CreateDate', 'GPSLatitude', 'GPSLatitudeRef', 'GPSLongitude', 'GPSLongitudeRef']
        })),
        new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Metadata timeout')), 5000); })
      ]);
      return {...normalize(tags, today), failed: false};
    } catch (_) { return {photographedOn: null, coordinateOverride: null, failed: true}; }
    finally { clearTimeout(timer); }
  }
  root.recordMetadata = {read, normalize, captureDate};
})(typeof window === 'undefined' ? globalThis : window);
