// スマホの操作のページ（home.html）の、5Bの線の置き場へ書く鍵と署名の式を、答えの決まった見本
// （tools/dev/parity/store_key.json、案-PC-7、2026-12-13）で確かめる。PCの式と5Bの式は test_course_sync.py が同じ見本で見る。
// ページの中から hexBytes・toHex・hmacHex の定義だけを抜き出し、Node の WebCrypto（ブラウザと同じ crypto.subtle）で動かす。
//   node tools/home_telemetry/test_store_key.cjs
'use strict';
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const vm = require('vm');

const page = fs.readFileSync(path.join(__dirname, 'home.html'), 'utf8');
const data = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'dev', 'parity', 'store_key.json'), 'utf8'));
const grab = re => { const m = page.match(re); assert(m, 'home.html に見つからない: ' + re); return m[0]; };
const code = [
  grab(/const hexBytes = [^\n]*/),
  grab(/const toHex = [^\n]*/),
  grab(/async function hmacHex\(keyHex, text\) \{[\s\S]*?\n\}/),
  // 置き場へ書くときの組み立て（storeWrite の中と同じ形）
  'async function storeSign(secret, t, kind, text) { const key = await hmacHex(secret, "ecologger-5b-store"); return { key, sig: await hmacHex(key, `${t}|${kind}|${text}`) }; }',
].join('\n');
assert(page.includes("await hmacHex(secret, 'ecologger-5b-store')"), 'storeWrite の鍵の作り方が変わった');
assert(page.includes('sig: await hmacHex(key, `${t}|${kind}|${text}`)'), 'storeWrite の署名の作り方が変わった');
const ctx = { crypto: globalThis.crypto, TextEncoder, Uint8Array };
vm.createContext(ctx);
vm.runInContext(code + '\nthis.storeSign = storeSign;', ctx);

(async () => {
  let n = 0;
  for (const c of data.cases) {
    for (const m of c.sigs) {
      const got = await ctx.storeSign(c.secret, m.t, m.kind, m.text);
      assert.strictEqual(got.key, c.store_key);
      assert.strictEqual(got.sig, m.sig, `t=${m.t}`);
      n++;
    }
  }
  console.log(`ok: home.html の鍵と署名が見本の ${n} 件と同じ`);
})().catch(e => { console.error(e); process.exit(1); });
