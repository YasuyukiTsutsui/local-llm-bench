// モデルへの問い合わせを中継し、アプリ作りの間だけ考える深さを上げる。
//   node effort.js <受ける番号> <渡す番号>
// 深さは hooks.py の route が /tmp/harness/effort に書く。空なら何も変えない。
const http = require('http'), fs = require('fs');
const [from, to] = process.argv.slice(2).map(Number);
const FILE = (process.env.HARNESS_STATE || '/tmp/harness') + '/effort';

function deeper(raw) {
  try {
    const effort = fs.readFileSync(FILE, 'utf8').trim();
    if (!/^(low|medium|high)$/.test(effort)) return raw;
    const body = JSON.parse(raw);
    body.output_config = { ...body.output_config, effort };
    return Buffer.from(JSON.stringify(body));
  } catch { return raw; }      // 読めなければ、そのまま渡す
}

http.createServer((req, res) => {
  const parts = [];
  req.on('data', d => parts.push(d));
  req.on('end', () => {
    let body = Buffer.concat(parts);
    if (req.method === 'POST' && /\/v1\/messages(\?|$)/.test(req.url)) body = deeper(body);
    const headers = { ...req.headers, 'content-length': body.length };
    delete headers['transfer-encoding'];
    const up = http.request({ host: '127.0.0.1', port: to, method: req.method, path: req.url, headers }, r => { res.writeHead(r.statusCode, r.headers); r.pipe(res); r.on('error', () => res.destroy()); });
    up.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end(); });
    res.on('close', () => up.destroy());      // 利用者が止めたら、モデルも止める
    up.end(body);
  });
}).listen(from, '127.0.0.1');
