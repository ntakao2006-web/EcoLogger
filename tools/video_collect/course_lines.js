// PCのアプリの「コースと線」の段（2026-11-13、SP-4-4・SP-4-10・SP-4-11。SPEC.md 4章 T-5、7-5）。
// video_collect.html のあとに読み込む（$・esc・chip・last・load を使う）。video_collect.py が /course_lines.js で配る。
//
// 2026-12-03（SP-14-4）から、線を引く・直すのはEcoLogger Analysisだけ（SPEC.md 7-7・7-8。同じことを2か所でできるようにしない）。
// ここに残すのは、見るのと「コースを替える」だけ：
//   航空写真（国土地理院のタイル）の上に、本体の線かPCのコースの設定の線を、本当の幅と向きで描く。写真が読めない所は、方眼の上に同じ縮尺で描く
//   PCにある設定の線を、そのまま本体へ入れる（コースを替える）。入れる前に変わる所を見せる。LTEのときと、レーシングスピード以上のときは4桁の確認
//   Analysisの「本体へ入れる…」も、このアプリの /api/op/line_plan・line_set を使う（Analysisは本体とつながない）
// 前のエディター（見本 docs/design/ecologger_app_mock.html を移したもの）は、git の履歴（c8c50d0 まで）にある。
// 線は本体の lap.json の line と同じ平らな形（コントロールラインは直下、start・goal、sectors）で受け渡しし、
// 図の中では1本ずつの並び [{kind, lat, lon, bearing, width}] で持つ（kind：c・st・go・s）。

const KIND = { c: ['コントロールライン', '#ef4444', '周を数える'], st: ['スタート', '#f59e0b', '最初の1回（スタートが別の場所のとき）'], go: ['ゴール', '#a855f7', '最後の1回（ゴールが別の場所のとき）'], s: ['セクターの終わり', '#38bdf8', '区間を分ける'] };
const RACE_KEYS = ['min_lap_s', 'max_lap_s', 'total_laps', 'time_limit_s', 'margin_s', 'pit_offset_m', 'pit_max_kmh'];   // 線のほかにコースの設定が持つ値
const HOME = { lat: 36, lon: 138 };   // 線もコースの設定も無いときに写真を開く場所（日本のまんなかあたり）
function nameLines(ls) { let n = 0; ls.forEach(l => { l.name = l.kind === 's' ? `セクター${++n}の終わり` : KIND[l.kind][0]; }); return ls; }
function flatToLines(line) {
  const out = [], g = (kind, x) => ({ kind, lat: x.lat, lon: x.lon, bearing: x.bearing ?? null, width: x.width_m ?? 30 });
  if (!line || !line.enabled || line.lat == null || line.lon == null) return out;
  out.push(g('c', line));
  if (line.start) out.push(g('st', line.start));
  if (line.goal) out.push(g('go', line.goal));
  (line.sectors || []).forEach(x => out.push(g('s', x)));
  return nameLines(out);
}
function linesToFlat(lines, extra) {
  // 場所は7桁（約1 cm）に丸めて渡す：本体へ入れる線とPCの設定に残す線が同じ値になり、「設定と同じ線」と分かるように
  const gate = l => ({ lat: +l.lat.toFixed(7), lon: +l.lon.toFixed(7), bearing: l.bearing, width_m: l.width }), one = k => lines.find(l => l.kind === k);
  return { ...(extra || {}), ...(one('c') ? gate(one('c')) : {}), start: one('st') ? gate(one('st')) : null, goal: one('go') ? gate(one('go')) : null, sectors: lines.filter(l => l.kind === 's').map(gate) };
}
const raceOf = line => Object.fromEntries(RACE_KEYS.filter(k => line && k in line).map(k => [k, line[k]]));
const degText = b => b == null ? '通ったときに覚える' : `${b}°`;

// ---------------------------------------------------------------- 図（航空写真の上に線を実寸で描く）
const TILE = (z, x, y) => `https://cyberjapandata.gsi.go.jp/xyz/seamlessphoto/${z}/${x}/${y}.jpg`;
function tileXY(lat, lon, z) { const n = 2 ** z, r = lat * Math.PI / 180; return [(lon + 180) / 360 * n, (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * n]; }
function fromTile(x, y, z) { const n = 2 ** z; return { lon: x / n * 360 - 180, lat: Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) * 180 / Math.PI }; }
const mppAt = (lat, z) => 156543.03392 * Math.cos(lat * Math.PI / 180) / 2 ** z;
function drawMap(elId, noteId, lines, center, z, handle) {
  // 航空写真（国土地理院のタイル）を並べ、その上に線を実寸で描く。写真が読めない所では方眼の上に同じ縮尺で描く
  const el = $(elId), W = el.clientWidth || 640, H = el.clientHeight || 360;
  const tz = Math.min(Math.floor(z), 18), S = 256 * 2 ** (z - tz);   // 写真は18までしか無いので、それより寄るときは引き伸ばす
  const [cx, cy] = tileXY(center.lat, center.lon, tz), mpp = mppAt(center.lat, z);
  const key = [center.lat, center.lon, z, W, H].join(',');
  if (el.dataset.key !== key) {
    let html = '';
    for (let tx = Math.floor(cx - W / 2 / S); tx <= Math.floor(cx + W / 2 / S); tx++) for (let ty = Math.floor(cy - H / 2 / S); ty <= Math.floor(cy + H / 2 / S); ty++)
      html += `<img alt="" draggable="false" src="${TILE(tz, tx, ty)}" style="width:${S}px; height:${S}px; left:${Math.round((tx - cx) * S + W / 2)}px; top:${Math.round((ty - cy) * S + H / 2)}px" onerror="this.remove(); document.getElementById('${noteId}').hidden = false">`;
    if (!el.querySelector('svg')) el.innerHTML = '<div class="photo"></div><svg></svg><span class="credit">航空写真：国土地理院</span>';
    el.querySelector('.photo').innerHTML = html; el.querySelector('svg').setAttribute('viewBox', `0 0 ${W} ${H}`);
    el.dataset.key = key;
    $(noteId).hidden = true; $(noteId).textContent = '航空写真を読み込めない所があるので（ネットにつながっていない・その場所の写真が無い）、そこは方眼の上に同じ縮尺で描いています（線の位置・向き・幅は実寸）。';
  }
  el._view = { cx, cy, z: tz, S, W, H, mpp };
  let svg = '';
  lines.forEach((l, k) => {
    const [lx, ly] = tileXY(l.lat, l.lon, tz), x = (lx - cx) * S + W / 2, y = (ly - cy) * S + H / 2, half = Math.max(3, l.width / 2 / mpp);
    const col = KIND[l.kind][1], op = l.dim ? 0.45 : 1, label = `<text x="${x + 8}" y="${y - half - 6}" font-size="12" font-weight="700" fill="#fff" stroke="#000" stroke-width="3" paint-order="stroke">${esc(l.name)}</text>`;
    if (l.bearing == null) {   // 向きをまだ覚えていない線（本体は、通ったときの向きを覚える）：幅を直径とする円で描く
      svg += `<g opacity="${op}"><circle cx="${x}" cy="${y}" r="${half}" fill="none" stroke="#fff" stroke-width="7"/><circle cx="${x}" cy="${y}" r="${half}" fill="none" stroke="${col}" stroke-width="4" stroke-dasharray="8 6"/>${label}</g>`;
      if (handle === k) svg += [['b', x + half, y], ['c', x, y]].map(([h, hx, hy]) => grip(h, hx, hy)).join('');
      return;
    }
    const rad = l.bearing * Math.PI / 180, nx = Math.cos(rad), ny = Math.sin(rad), dx = Math.sin(rad), dy = -Math.cos(rad), arrow = Math.max(18, Math.min(60, 25 / mpp));
    svg += `<g opacity="${op}"><line x1="${x - nx * half}" y1="${y - ny * half}" x2="${x + nx * half}" y2="${y + ny * half}" stroke="#fff" stroke-width="7" stroke-linecap="round"/>`
      + `<line x1="${x - nx * half}" y1="${y - ny * half}" x2="${x + nx * half}" y2="${y + ny * half}" stroke="${col}" stroke-width="4" stroke-linecap="round"/>`
      + `<line x1="${x}" y1="${y}" x2="${x + dx * arrow}" y2="${y + dy * arrow}" stroke="#22c55e" stroke-width="3" marker-end="url(#ah)"/>${label}</g>`;
    if (handle === k) svg += [['a', x - nx * half, y - ny * half], ['b', x + nx * half, y + ny * half], ['c', x, y]].map(([h, hx, hy]) => grip(h, hx, hy)).join('');
  });
  const bar = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000].find(m => m / mpp >= 60) || 5000;
  svg += `<g><rect x="10" y="${H - 26}" width="${bar / mpp}" height="5" fill="#fff" stroke="#000"/><text x="10" y="${H - 30}" font-size="11" fill="#fff" stroke="#000" stroke-width="3" paint-order="stroke">${bar} m</text></g>`;
  el.querySelector('svg').innerHTML = svg;
}
const grip = (h, hx, hy) => `<circle data-h="${h}" cx="${hx}" cy="${hy}" r="${h === 'c' ? 9 : 7}" fill="${h === 'c' ? '#fde047' : '#fff'}" stroke="#000" stroke-width="2" style="cursor:${h === 'c' ? 'move' : 'grab'}; touch-action:none"/>`;

// ---------------------------------------------------------------- いまの車・コース、線の図
const LN = { src: null, srcSig: '', picked: false, view: 'all', drawn: '', shownEnd: 0, plan: null, code: '' };
const lnCourses = () => ((last && last.course && last.course.courses) || []).filter(c => c.line);
const lnCourse = id => lnCourses().find(c => c.id === id);
const lnDevice = () => last && last.course && last.course.device;
const lnSrcLine = () => LN.src === 'device' ? (lnDevice() || {}).line : (lnCourse(LN.src) || {}).line;
const clock = t => new Date(t * 1000).toLocaleTimeString('ja-JP', { hour: '2-digit', minute: '2-digit' });
const lnNote = (html, bad) => { $('ln-out').innerHTML = html ? `<div class="opres ${bad ? 'bad' : ''}">${html}</div>` : ''; };
const lnMsg = (text, bad) => { $('ln-msg').textContent = text; $('ln-msg').style.color = bad ? 'var(--bad)' : ''; };
function lnRacing() {   // 確認を1つ増やす速さ：[km/h, どこから決めたか]
  const c = last && last.course, dev = lnDevice(), co = lnCourse(dev && dev.live && dev.match) || lnCourse(LN.src);
  return co ? [co.racing_speed_kmh, `コースの設定「${co.id}」`] : [(c && c.default_racing_kmh) || 60, 'コースの設定が分からないときの目安'];
}
function lnHome() {   // 線が1本も無いときに写真を開く場所
  const ls = flatToLines(lnSrcLine()), co = lnCourses()[0];
  return ls.length ? { lat: ls[0].lat, lon: ls[0].lon } : co ? { lat: co.line.lat, lon: co.line.lon } : { ...HOME };
}
function fitZoom(lines, W, H) {   // 線がぜんぶ入る寄り方
  const lat = lines.reduce((a, l) => a + l.lat, 0) / lines.length, lon = lines.reduce((a, l) => a + l.lon, 0) / lines.length;
  const span = Math.max(...lines.map(l => Math.max(Math.abs(l.lat - lat) * 111320 * 2 / H, Math.abs(l.lon - lon) * 111320 * Math.cos(lat * Math.PI / 180) * 2 / W) + l.width / Math.min(W, H)));
  return [{ lat, lon }, [18, 17, 16, 15, 14, 13, 12].find(z => span / mppAt(lat, z) <= 0.8) || 12];
}
function drawNow(lines) {
  const el = $('ln-map'); $('ln-empty').hidden = lines.length > 0;
  if (!lines.length) return drawMap('ln-map', 'ln-map-note', [], lnHome(), 17);
  if (LN.view === 'all') { const [center, z] = fitZoom(lines, el.clientWidth || 640, el.clientHeight || 360); drawMap('ln-map', 'ln-map-note', lines, center, z); }
  else drawMap('ln-map', 'ln-map-note', lines.map((l, k) => k === LN.view ? l : { ...l, dim: true }), lines[LN.view], 18);
}
function renderLines(s) {
  const c = s.course; if (!c) return;
  const dev = c.device, courses = lnCourses();
  // 見る線：本体の線（読めていれば）と、PCにあるコースの設定
  const opts = [...(dev ? [['device', dev.live ? '本体のいまの線' : '最後に分かっている本体の線']] : []), ...courses.map(x => [x.id, `PCにある設定：${x.name}（${x.id}）`])];
  const sig = JSON.stringify(opts);
  if (sig !== LN.srcSig) {
    LN.srcSig = sig;
    if (!opts.some(o => o[0] === LN.src) || (dev && !LN.picked)) LN.src = opts.length ? opts[0][0] : null;
    $('ln-src').innerHTML = opts.length ? opts.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join('') : '<option value="">（見られる線がありません）</option>';
    $('ln-src').value = LN.src ?? ''; LN.drawn = '';
  }
  // 車とコース
  const veh = dev && dev.vehicle, live = dev && dev.live, matched = live && lnCourse(dev.match), hasLine = live && flatToLines(dev.line).length > 0;
  const car = !c.connected ? '本体が読めていないので、分かりません' : !veh ? '本体が読んでいる信号を、PCにある車の設定と比べられませんでした'
    : veh.same ? `本体が読んでいる信号は、車の設定「${esc(veh.id)}」（${esc(veh.name)}）と同じです ${chip('同じ', 'ok')}`
    : `本体が読んでいる信号は、車の設定「${esc(veh.id)}」と違う所が ${veh.count} つあります ${chip('違う', 'warn')}<details><summary>違う所（はじめの${veh.diffs.length}つ）</summary>${veh.diffs.map(d => `<div class="sub">${esc(d)}</div>`).join('')}</details>`;
  const course = !live ? `本体の線は読めていません ${chip('分からない')}` : matched ? `<b>${esc(matched.name)}</b>（コースの設定「${esc(matched.id)}」と同じ線）${chip('設定と同じ', 'ok')}`
    : hasLine ? `<b>設定に無い線</b>（PCにあるどのコースの設定とも違います）${chip('設定に無い線', 'warn')}` : `<b>本体に線がありません</b>（ラップは数えません）${chip('線なし', 'bad')}`;
  const v = live ? dev.speed_kmh : null;
  $('ln-head').innerHTML = `<div>車：${car}</div><div class="sub">本体は車の名前を持っていないので、読んでいる信号を設定と比べています（車の切り替えは、ここではできません）。</div>
    <div style="margin-top:6px">コース：${course}</div>` + (live ? `<div class="sub">${v == null ? '車速は分かりません（測位していない・値が届いていない）。止まっているものとして扱います。' : `車速 ${Math.round(v)} km/h`}${dev.running ? '・いま1周を数えている途中' : ''}${dev.laps != null ? `・完了 ${esc(dev.laps)}周` : ''}</div>` : '');
  // スマホで直して「本体へ入れて」と頼まれた線（SP-14-7。5Bから降りてきた写し。本体がその線になると消える）
  const asked = ((s.sync && s.sync.phone) || []).filter(p => lnCourse(p.id) && !(live && dev.match === p.name));
  $('ln-phone').hidden = !asked.length;
  $('ln-phone').innerHTML = asked.map(p => `<div>スマホで直した線があります：<b>${esc(p.name)}</b>（${clock(p.updated / 1000)}）。ロガーのLTEで届かなかったので、保存だけしてあります。 <button data-phone="${esc(p.id)}">本体へ入れる…</button></div>`).join('');
  $('ln-unread').hidden = c.connected;
  if (!c.connected) $('ln-unread').textContent = '本体の線は読めていません（ロガーがUSB・テザリングでつながっていません）。PCにあるコースの設定を見ることはできます。本体へ入れるときは、LTEで送ります。'
    + (dev ? `「最後に分かっている本体の線」は、${clock(dev.read_at)} に${dev.sent ? 'LTEで送って、本体の返事と照らした線' : '本体から読んだ線'}です。` : '') + (c.error ? ` ${c.error}` : '');
  $('ln-chip').innerHTML = LN.src === 'device' ? (live ? chip(`本体から読んだ値（${Math.max(0, Math.round(s.time - dev.read_at))}秒前・${c.via}）`, 'ok') : chip(`最後に分かっている値（${clock(dev.read_at)}）`, 'warn'))
    : LN.src ? chip('PCにある設定（本体の線ではありません）', 'info') : '';
  const [limit, why] = lnRacing();
  $('ln-gate').textContent = ` 線はいつでも変えられます。LTEで送るときと、${limit} km/h 以上で走っているとき（${why}）は、送る前に確認の数字を入れる手順が1つ増えます。`;
  // 図と表（中身か大きさが変わったときだけ描き直す）
  const lines = flatToLines(lnSrcLine());
  if (typeof LN.view === 'number' && LN.view >= lines.length) LN.view = 'all';
  const key = JSON.stringify([LN.src, LN.view, lines, $('ln-map').clientWidth]);
  if (!$('tab-now').hidden && key !== LN.drawn) {
    LN.drawn = key;
    $('ln-tabs').innerHTML = lines.length > 1 ? [['all', '全体'], ...lines.map((l, k) => [k, l.name])].map(([k, t]) => `<button class="${String(k) === String(LN.view) ? 'primary' : ''}" data-view="${k}">${esc(t)}</button>`).join('') : '';
    $('ln-table').querySelector('tbody').innerHTML = lines.map(l => `<tr><td><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${KIND[l.kind][1]}"></span> ${esc(l.name)}</td><td>${KIND[l.kind][2]}</td><td>${l.lat.toFixed(7)}, ${l.lon.toFixed(7)}</td><td>${l.width} m</td><td>${degText(l.bearing)}</td></tr>`).join('');
    drawNow(lines);
  }
  $('ln-apply').hidden = !(LN.src && LN.src !== 'device');
  // 進み具合と結果（いまの様子の操作と同じバー。線を入れる操作のぶんだけ、この段にも出す）
  const op = s.now && s.now.op, mine = op && op.kind === 'line';
  $('ln-run').hidden = !(mine && op.running);
  if (mine && op.running) {
    const t = Math.max(0, s.time - op.started);
    $('ln-run-text').textContent = `${op.name}：${op.via}で送りました。${op.via === 'LTE' ? 'ロガーの返事' : '本体の返事'}を待っています…（${Math.round(t)}秒／最大${op.seconds}秒）`;
    $('ln-run-bar').style.width = Math.min(100, t / op.seconds * 100) + '%';
  }
  if (mine && !op.running && op.ended !== LN.shownEnd) {   // 終わった結果は1回だけ描く
    const first = LN.shownEnd === 0 && s.time - op.ended > 60; LN.shownEnd = op.ended;
    if (!first) lnNote(`<b>${op.ok ? '終わりました' : 'できませんでした'}：${esc(op.name)}（${esc(op.via)}）</b><br>` + op.lines.map(esc).join('<br>'), !op.ok);
    if (op.ok && !first) {   // 入ったら、下書きを閉じて、本体から読み直した線を出す
      $('ln-confirm').hidden = true; lnMsg('');
      if (lnDevice()) { LN.src = 'device'; LN.picked = false; $('ln-src').value = 'device'; }
      LN.view = 'all'; LN.drawn = ''; renderLines(s);
    }
  }
}
window.renderLines = renderLines;
window.linesShown = () => { LN.drawn = ''; if (last) renderLines(last); };
window.addEventListener('resize', () => { if (!$('tab-now').hidden) window.linesShown(); });
$('ln-src').addEventListener('change', () => { LN.src = $('ln-src').value || null; LN.picked = true; LN.view = 'all'; LN.drawn = ''; lnMsg(''); if (last) renderLines(last); });
$('ln-tabs').addEventListener('click', e => { const b = e.target.closest('button[data-view]'); if (!b) return; LN.view = b.dataset.view === 'all' ? 'all' : +b.dataset.view; if (last) renderLines(last); });

// ---------------------------------------------------------------- 本体へ入れる（変わる所を見せる → 要るときは4桁 → 送る → 読み直した値）
async function lnCall(path, body = {}) {
  try {
    const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Video-Collect': '1' }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    return { ...d, ok: r.ok, error: d.error || (r.ok ? '' : r.statusText) };
  } catch (x) { return { ok: false, error: 'アプリが止まっています（黒い窓を閉じましたか）' }; }
}
async function lnPlan(line, course) {
  lnNote(''); $('ln-confirm').hidden = true;
  const r = await lnCall('/api/op/line_plan', { line, course });
  if (!r.ok) return lnNote('<b>いまは使えません。</b>' + esc(r.error), true);
  if (r.problems) return lnNote(`<b>入れていません。線の形がおかしい所があります。</b><ul>${r.problems.map(p => `<li>${esc(p)}</li>`).join('')}</ul>`, true);
  LN.plan = { line, course, byName: r.by_name };
  LN.code = r.need_code ? String(1000 + Math.floor(Math.random() * 9000)) : '';
  $('lnc-title').textContent = r.title;
  $('lnc-diff').innerHTML = `<ul>${r.changes.map(t => `<li>${esc(t)}</li>`).join('')}</ul>` + r.notes.map(n => `<div style="font-size:13px; margin-top:2px">${esc(n)}</div>`).join('');
  $('lnc-code-row').hidden = !r.need_code; $('lnc-code').textContent = LN.code; $('lnc-input').value = ''; $('lnc-msg').textContent = '';
  $('lnc-send').textContent = r.direct ? '本体へ入れる' : '送る（線まるごと）';
  $('lnc-name').hidden = !r.by_name; $('lnc-name').textContent = r.by_name ? `名前だけ送る（本体に入れてある設定「${r.by_name}」を選ぶ）` : '';
  $('ln-confirm').hidden = false; $('ln-confirm').scrollIntoView({ block: 'nearest' }); if (r.need_code) $('lnc-input').focus();
}
async function lnSend(byName) {
  if (LN.code && $('lnc-input').value.trim() !== LN.code) { $('lnc-msg').textContent = '数字が違います。上の4桁をそのまま入れてください。'; return; }
  const p = LN.plan; if (!p) return;
  $('ln-confirm').hidden = true;
  const r = await lnCall('/api/op/line_set', { line: p.line, course: p.course, confirmed: !!LN.code, by_name: byName ? p.byName : null });
  if (!r.ok) lnNote('<b>いまは使えません。</b>' + esc(r.error), true);
  load();
}
$('ln-phone').addEventListener('click', e => { const b = e.target.closest('button[data-phone]'); if (!b) return; const co = lnCourse(b.dataset.phone); if (!co) return;
  LN.src = co.id; LN.picked = true; $('ln-src').value = co.id; LN.view = 'all'; LN.drawn = ''; if (last) renderLines(last); lnMsg(''); lnPlan(linesToFlat(flatToLines(co.line), raceOf(co.line)), co.id); });
$('ln-apply').onclick = () => { const co = lnCourse(LN.src); if (!co) return; lnMsg(''); lnPlan(linesToFlat(flatToLines(co.line), raceOf(co.line)), co.id); };

$('ln-edit').onclick = async () => {   // 線を直すのはEcoLogger Analysisだけ（SP-14-4）
  const r = await lnCall('/api/analysis_app');
  lnMsg(r.ok ? 'EcoLogger Analysisを開きました。上の「コースだけ開く」でコースを選び、「線を直す」で直して「本体へ入れる…」を押すと、このアプリを通して本体へ入ります。' : 'Analysisを開けませんでした：' + r.error, !r.ok);
};
$('lnc-send').onclick = () => lnSend(false);
$('lnc-name').onclick = () => lnSend(true);
$('lnc-back').onclick = () => { $('ln-confirm').hidden = true; };
$('lnc-input').addEventListener('keydown', e => { if (e.key === 'Enter') $('lnc-send').click(); });
