const http = require("http");
const net = require("net");
const url = require("url");

const HOST = "127.0.0.1";
const PORT = 7861;
const TARGET_HOST = "127.0.0.1";
const TARGET_PORT = 8888;
const AUTH_HOST = "192.0.2.10";
const AUTH_PORT = 8091;
const AUTH_PATH = "/sso/api/me";
const LOGIN_BASE = "https://gantt.example.com/sso/login";

function cookieHeader(req) {
  return typeof req.headers.cookie === "string" ? req.headers.cookie : "";
}

function authCheck(req) {
  return new Promise((resolve) => {
    const request = http.request({
      hostname: AUTH_HOST,
      port: AUTH_PORT,
      path: AUTH_PATH,
      method: "GET",
      headers: { Accept: "application/json", Cookie: cookieHeader(req) },
      timeout: 5000,
    }, (response) => {
      response.resume();
      resolve(response.statusCode === 200);
    });
    request.on("error", () => resolve(false));
    request.on("timeout", () => { request.destroy(); resolve(false); });
    request.end();
  });
}

function loginLocation(req) {
  const host = req.headers.host || "tts.example.com";
  const requestUri = req.url || "/";
  return `${LOGIN_BASE}?return_to=${encodeURIComponent(`https://${host}${requestUri}`)}`;
}

function targetHeaders(req) {
  return {
    ...req.headers,
    host: `${TARGET_HOST}:${TARGET_PORT}`,
    "x-forwarded-host": req.headers.host || "tts.example.com",
    "x-forwarded-proto": "https",
  };
}

async function handle(req, res) {
  if (req.url === "/healthz") {
    res.writeHead(200, { "content-type": "text/plain", "cache-control": "no-store" });
    res.end("ok\\n");
    return;
  }
  if (!(await authCheck(req))) {
    if (req.method === "GET" || req.method === "HEAD") {
      res.writeHead(302, { Location: loginLocation(req), "cache-control": "no-store" });
      res.end();
    } else {
      res.writeHead(401, { "content-type": "application/json", "cache-control": "no-store" });
      res.end(JSON.stringify({ error: "unified_auth_required", loginUrl: loginLocation(req) }));
    }
    return;
  }
  const proxy = http.request({ hostname: TARGET_HOST, port: TARGET_PORT, path: req.url, method: req.method, headers: targetHeaders(req) }, (target) => {
    const headers = { ...target.headers, "cache-control": "private, no-store" };
    res.writeHead(target.statusCode || 502, headers);
    target.pipe(res);
  });
  proxy.on("error", () => { if (!res.headersSent) res.writeHead(502); res.end(); });
  req.pipe(proxy);
}

const server = http.createServer((req, res) => { handle(req, res).catch(() => { if (!res.headersSent) res.writeHead(500); res.end(); }); });

server.on("upgrade", async (req, socket, head) => {
  if (!(await authCheck(req))) {
    socket.write("HTTP/1.1 401 Unauthorized\\r\\nConnection: close\\r\\n\\r\\n");
    socket.destroy();
    return;
  }
  const upstream = net.connect(TARGET_PORT, TARGET_HOST, () => {
    const headers = Object.entries(targetHeaders(req)).map(([key, value]) => `${key}: ${value}`).join("\\r\\n");
    upstream.write(`GET ${req.url} HTTP/1.1\\r\\n${headers}\\r\\n\\r\\n`);
    if (head.length) upstream.write(head);
    socket.pipe(upstream).pipe(socket);
  });
  upstream.on("error", () => socket.destroy());
});

server.listen(PORT, HOST, () => console.log(`TTS unified auth proxy listening on http://${HOST}:${PORT}`));
