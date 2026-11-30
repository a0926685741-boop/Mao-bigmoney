// 交易規劃：直接執行 index.html 裡「個股頁」同一套壓撐與停損停利算法（buildZ、planSL），
// 讓網頁、選股頁、推播的數字完全一致。不需要任何金鑰。
// 用法：node plan.js   → 讀 data.json（加上 track/holdings_data.json，如果有），寫 track/plans.json
const fs = require('fs'), vm = require('vm');
const html = fs.readFileSync('index.html', 'utf8');
const js = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).join('\n');

// 從 index.html 取出需要的函式原始碼（以頂層宣告為界）
function grab(name) {
  const re = new RegExp('(^|\\n)(function ' + name + '\\(|const ' + name + '=)');
  const m = re.exec(js);
  if (!m) throw new Error('index.html 裡找不到 ' + name + '，個股頁的程式可能改過名字');
  const start = m.index + m[1].length;
  const rest = js.slice(start + 1);
  const next = rest.search(/\n(function |async function |const |let |var |\/\/ )/);
  return js.slice(start, next < 0 ? js.length : start + 1 + next);
}
const names = ['adjD', 'atrN', 'maN', 'agg', 'pivots', 'vprof', 'gaps', 'buildZ', 'planSL'];
const src = 'var VPN=120, OVO={net:1};\n' + names.map(grab).join('\n') +
  '\n;globalThis.buildZ=buildZ;globalThis.planSL=planSL;';
const ctx = {}; vm.createContext(ctx); vm.runInContext(src, ctx);

const R = JSON.parse(fs.readFileSync('rules.json', 'utf8'));
const D = JSON.parse(fs.readFileSync('data.json', 'utf8'));
let H = {};
try { H = JSON.parse(fs.readFileSync('track/holdings_data.json', 'utf8')).stocks || {}; } catch (e) {}
const stocks = Object.assign({}, H, D.stocks);  // data.json 的資料比較完整，優先
const rr = (R.exit || {}).rr_min || 2;
const r2 = x => x == null || !isFinite(x) ? null : Math.round(x * 100) / 100;
const out = {};
for (const [code, s] of Object.entries(stocks)) {
  try {
    if (!s.d || s.d.length < 40) continue;
    const Z = ctx.buildZ(s); if (!Z) continue;
    const last = Z.last, P = ctx.planSL(Z, last, 1, 0, 7);
    out[code] = {
      date: s.d[s.d.length - 1][0], last: r2(last), atr: r2(Z.atr),
      stop: r2(P.stop), stop_pct: r2((P.stop / last - 1) * 100), stop_src: P.useS ? '支撐下緣−0.3ATR' : '2ATR',
      T1: r2(P.T1), T2: r2(P.T2), T3: r2(P.T3), rr1: r2(P.rr1), rr_warn: P.rr1 == null || P.rr1 < rr,
      ma10: r2(P.trail[0]), chandelier: r2(P.trail[1])
    };
  } catch (e) { console.log(code, '計算失敗：', e.message); }
}
// 持股：用買進價（watch.txt 有寫就用，沒寫用買進日收盤）算停損
for (const [code, h] of Object.entries(H)) {
  if (!h.buy) continue;
  const s = D.stocks[code] || h; if (!s.d || s.d.length < 40) continue;
  try {
    const i = s.d.findIndex(r => r[0] >= h.buy); if (i < 0) continue;
    const entry = h.entry || s.d[i][4], Z = ctx.buildZ(s), P = ctx.planSL(Z, entry, 1, 0, 7);
    out[code] = Object.assign(out[code] || {}, { entry: r2(entry), stop_entry: r2(P.stop), T1_entry: r2(P.T1), rr_entry: r2(P.rr1) });
  } catch (e) { console.log(code, '持股停損計算失敗：', e.message); }
}
fs.mkdirSync('track', { recursive: true });
fs.writeFileSync('track/plans.json', JSON.stringify({ updated: new Date().toISOString(), rr_min: rr, note: '以最新收盤價當進場價估算；算法同個股頁（停損＝最近支撐區下緣再扣 0.3×ATR，太近或太遠改用 2×ATR；T1/T2＝上方壓力區；T3＝進場＋3R）。參考數字，非買賣建議。', plans: out }));
console.log('交易規劃 ' + Object.keys(out).length + ' 檔');
