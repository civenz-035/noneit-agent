"use strict";

const net = require("node:net");

function isPortFree(port, host = "127.0.0.1") {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.unref();
    server.once("error", () => resolve(false));
    server.listen({ port, host, exclusive: true }, () => {
      server.close(() => resolve(true));
    });
  });
}

/** First free port at or after startPort; throws when every attempt is taken. */
async function findFreePort(startPort, { host = "127.0.0.1", attempts = 20, probe = isPortFree } = {}) {
  const start = Number.isInteger(startPort) && startPort > 0 && startPort < 65536 ? startPort : 8000;
  for (let i = 0; i < attempts; i += 1) {
    const port = start + i;
    if (port > 65535) break;
    if (await probe(port, host)) return port;
  }
  throw new Error(`ไม่พบพอร์ตว่างในช่วง ${start}-${start + attempts - 1}`);
}

module.exports = { isPortFree, findFreePort };
