import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';

const assets = new Map([
  ['/', ['index.html', 'text/html; charset=utf-8']],
  ['/style.css', ['style.css', 'text/css; charset=utf-8']],
  ['/app.js', ['app.js', 'text/javascript; charset=utf-8']],
  ['/replay.js', ['replay.js', 'text/javascript; charset=utf-8']],
  ['/kp.json', ['kp.json', 'application/json']],
  ['/earth.webp', ['earth.webp', 'image/webp']],
]);

createServer(async (request, response) => {
  const asset = assets.get(request.url?.split('?')[0]);
  if (!asset) {
    response.writeHead(404).end('Not found');
    return;
  }
  try {
    const body = await readFile(new URL('./public/' + asset[0], import.meta.url));
    response.writeHead(200, { 'Content-Type': asset[1] }).end(body);
  } catch {
    response.writeHead(500).end('Asset unavailable');
  }
}).listen(Number(process.env.PORT ?? 3000), '0.0.0.0');
