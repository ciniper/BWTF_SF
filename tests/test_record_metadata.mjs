import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import '../app/static/record-metadata.js';
const require = createRequire(import.meta.url);
globalThis.exifr = require('../app/static/vendor/exifr-7.1.3.js');
const {normalize, read, captureDate} = globalThis.recordMetadata;

test('capture date preserves calendar day and rejects invalid/future dates', () => {
  assert.equal(captureDate('2026:11:30 23:59:59', '2026-12-05'), '2026-11-30');
  for (const value of ['2026:02:30 12:00:00', '2027:01:01 00:00:00', 'garbage', null]) assert.equal(captureDate(value, '2026-12-05'), null);
  assert.equal(normalize({DateTimeOriginal:'bad',CreateDate:'2026:11:01 10:00:00'},'2026-12-05').photographedOn,'2026-11-01');
});
test('GPS includes zero, excludes partial/nonfinite/out-of-range values', () => {
  assert.deepEqual(normalize({latitude:0,longitude:0},'2026-12-05').coordinateOverride,{lat:0,lon:0,source:'exif'});
  for(const tags of [{latitude:20},{latitude:NaN,longitude:20},{latitude:91,longitude:20},{latitude:20,longitude:181}]) assert.equal(normalize(tags,'2026-12-05').coordinateOverride,null);
});
function jpeg() {
  const t=Buffer.alloc(178);t.write('II');t.writeUInt16LE(42,2);t.writeUInt32LE(8,4);
  function entry(at,tag,type,count,value){t.writeUInt16LE(tag,at);t.writeUInt16LE(type,at+2);t.writeUInt32LE(count,at+4);t.writeUInt32LE(value,at+8);}
  t.writeUInt16LE(2,8);entry(10,0x8769,4,1,38);entry(22,0x8825,4,1,76);
  t.writeUInt16LE(1,38);entry(40,0x9003,2,20,56);t.write('2026:11:30 23:59:59\0',56);
  t.writeUInt16LE(4,76);entry(78,1,2,2,78);entry(90,2,5,3,130);entry(102,3,2,2,87);entry(114,4,5,3,154);
  [37,47,17,122,29,30].forEach((v,i)=>{t.writeUInt32LE(v,130+i*8);t.writeUInt32LE(1,134+i*8);});
  const segment=Buffer.concat([Buffer.from('Exif\0\0'),t]);const header=Buffer.from([255,216,255,225,0,0]);header.writeUInt16BE(segment.length+2,4);
  return Buffer.concat([header,segment,Buffer.from([255,217])]);
}
test('vendored parser extracts date and west-hemisphere GPS from actual JPEG bytes',async()=>{
  const bytes=jpeg();const result=await read({arrayBuffer:async()=>bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength)},'2026-12-05');
  assert.equal(result.failed,false);assert.equal(result.photographedOn,'2026-11-30');assert.equal(result.photographedTime,'23:59:59');
  assert.ok(Math.abs(result.coordinateOverride.lat-37.78805556)<0.000001);
  assert.ok(Math.abs(result.coordinateOverride.lon+122.49166667)<0.000001);
  assert.equal(result.coordinateOverride.source,'exif');
});
test('unreadable images fail gracefully without fabricated metadata',async()=>{
  const result=await read({arrayBuffer:async()=>new ArrayBuffer(12)},'2026-12-05');
  assert.equal(result.failed,true);assert.equal(result.photographedOn,null);assert.equal(result.coordinateOverride,null);
});


test('photo time is never invented for old uploads and rejects invalid clock values',()=>{
  assert.equal(normalize({},'2026-12-05').photographedTime,null);
  assert.equal(normalize({DateTimeOriginal:'2026:11:30 25:99:00'},'2026-12-05').photographedTime,null);
  assert.equal(normalize({DateTimeOriginal:'2026:11:30 00:01:02'},'2026-12-05').photographedTime,'00:01:02');
});
