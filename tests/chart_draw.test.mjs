import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const html = readFileSync(new URL('../dashboard/markets/index.html', import.meta.url), 'utf8').replaceAll('\r\n', '\n');
const src = html.slice(html.indexOf('const SCD_KEY'), html.indexOf('function scTool('));
const store = new Map();
const localStorage = {getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k)};
const { scBarOf, scDragBars, scLines, scSaveLines } = new Function('localStorage', `${src}; return {scBarOf, scDragBars, scLines, scSaveLines};`)(localStorage);

test('날짜를 일봉·주봉의 봉 번호로 바꾼다', () => {
  const day = ['2026-12-14', '2026-12-15', '2026-12-16', '2026-12-21'];
  assert.deepEqual(['2026-12-14', '2026-12-16', '2026-12-18', '2026-12-30'].map(d => scBarOf(day, d, false)), [0, 2, 2, 3]);
  assert.equal(scBarOf(['2026-12-07', '2026-12-14', '2026-12-21'], '2026-12-17', true), 1);
  assert.equal(scBarOf(day, '2026-12-07', false), -5);
  assert.equal(scBarOf(day, '2026-12-07', true), -1);
});

test('선은 종목별로 저장되고 깨진 값은 빈 목록으로 읽는다', () => {
  const l = [{id: 1, k: 'h', p: 100}];
  assert.equal(scSaveLines('005930', l), true);
  assert.deepEqual(scLines('005930'), l);
  assert.deepEqual(scLines('000660'), []);
  scSaveLines('005930', []);
  assert.equal(store.size, 0);
  store.set('sc_draw_v1:005930', '{깨짐');
  assert.deepEqual(scLines('005930'), []);
});

test('끌어서 옮길 때 차트 범위와 시작·끝 순서를 지킨다', () => {
  assert.equal(scDragBars([2, 5], -1, 10, 10), 4);
  assert.equal(scDragBars([2, 5], -1, -10, 10), -2);
  assert.equal(scDragBars([2, 5], 0, 10, 10), 2);
  assert.equal(scDragBars([2, 5], 1, -10, 10), -2);
  assert.equal(scDragBars([-3, 5], -1, 2, 10), 0);
  assert.equal(scDragBars([-3, 5], 1, 2, 10), 2);
});
