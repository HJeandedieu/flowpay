import http from 'node:http';
import https from 'node:https';
import { readFile, stat } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(fileURLToPath(import.meta.url));
const types = { '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml', '.webp': 'image/webp', '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8' };
const port = Number(process.env.PORT || 5173);
const api = new URL(process.env.FLOWPAY_API_URL || 'http://127.0.0.1:8000/api/v1/');
if (api.username || api.password || api.search || api.hash || !api.pathname.endsWith('/api/v1/') || !['http:', 'https:'].includes(api.protocol) || (api.protocol === 'http:' && !['127.0.0.1', 'localhost', '[::1]'].includes(api.hostname))) {
  throw new Error('FLOWPAY_API_URL must end in /api/v1/, contain no credentials and use trusted HTTPS or loopback HTTP.');
}
const fixtures = process.env.FLOWPAY_ENABLE_FIXTURES === '1';
const demoLabel = (process.env.FLOWPAY_DEMO_LABEL || '').slice(0,160);

function unavailable(response) {
  if (response.headersSent) { response.destroy(); return; }
  response.writeHead(503, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  response.end(JSON.stringify({ error: { code: 'local_api_unavailable', message: 'The local FlowPay API is unavailable. Start Django, check FLOWPAY_API_URL on the frontend server, then retry. Connection settings are available from the sign-in page.', details: {} } }));
}

function proxy(request, response, url) {
  const upstream = new URL(api.href);
  upstream.pathname = api.pathname + url.pathname.slice('/api/v1/'.length);
  upstream.search = url.search;
  if (!upstream.pathname.startsWith(api.pathname)) { response.writeHead(400); response.end(); return; }
  const headers = {};
  for (const name of ['accept', 'content-type', 'content-length', 'authorization', 'idempotency-key', 'x-request-id']) {
    if (request.headers[name]) headers[name] = request.headers[name];
  }
  const transport = upstream.protocol === 'https:' ? https : http;
  const outgoing = transport.request(upstream, { method: request.method, headers }, incoming => {
    // Do not follow redirects or forward cookies through the development API proxy.
    if (incoming.statusCode >= 300 && incoming.statusCode < 400) { incoming.resume(); unavailable(response); return; }
    const returned = { 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' };
    for (const name of ['content-type', 'content-disposition', 'retry-after', 'x-request-id', 'x-export-row-count']) {
      if (incoming.headers[name]) returned[name] = incoming.headers[name];
    }
    response.writeHead(incoming.statusCode, returned);
    incoming.on('error', () => response.destroy());
    incoming.pipe(response);
  });
  outgoing.setTimeout(15000, () => outgoing.destroy(new Error('API timeout')));
  outgoing.on('error', () => unavailable(response));
  request.on('aborted', () => outgoing.destroy());
  request.pipe(outgoing);
}

const server = http.createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost');
    if (url.pathname.startsWith('/api/v1/')) {
      if (!['GET', 'HEAD', 'POST', 'PATCH', 'PUT', 'DELETE', 'OPTIONS'].includes(request.method)) { response.writeHead(405); response.end(); return; }
      proxy(request, response, url); return;
    }
    if (!['GET', 'HEAD'].includes(request.method)) { response.writeHead(405); response.end(); return; }
    const relative = decodeURIComponent(url.pathname).replace(/^\/+/, '') || 'index.html';
    const file = path.resolve(root, relative);
    if (!file.startsWith(root + path.sep)) { response.writeHead(403); response.end(); return; }
    if (relative === 'config.js') {
      const publicConfig = { demoLabel, mode: 'live', allowFixtureMode: fixtures, backendApiBaseUrl: api.href, backendAdminUrl: new URL('/admin/', api).href, locale: 'en-RW', timezone: 'Africa/Kigali' };
      const script = `window.CASHWATER_CONFIG = ${JSON.stringify(publicConfig)};\nwindow.CASHWATER_CONFIG.apiBaseUrl = new URL('/api/v1/', window.location.origin).href;\n`;
      response.writeHead(200, { 'Content-Type': types['.js'], 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
      response.end(request.method === 'HEAD' ? undefined : script); return;
    }
    if (!['index.html', 'styles.css', 'app.js', 'app.html', 'workspace.css', 'tokens.css'].includes(relative) && !relative.startsWith('assets/') && !/^workspace\/[a-z-]+\.js$/.test(relative)) { response.writeHead(404); response.end(); return; }
    if (!(await stat(file)).isFile()) throw new Error('Not a file');
    response.writeHead(200, { 'Content-Type': types[path.extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff' });
    response.end(request.method === 'HEAD' ? undefined : await readFile(file));
  } catch { response.writeHead(404); response.end('Not found'); }
});
server.listen(port, '127.0.0.1', () => {
  console.log(`FlowPay local frontend: http://127.0.0.1:${server.address().port}`);
  console.log(`API proxy target: ${api.href}`);
  if (fixtures) console.log('Isolated browser fixtures explicitly enabled; API mode remains the default.');
});
process.on('SIGINT', () => server.close(() => process.exit(0)));
