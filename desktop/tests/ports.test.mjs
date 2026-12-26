import test from "node:test";
import assert from "node:assert/strict";
import ports from "../src/lib/ports.js";

const { findFreePort } = ports;

test("findFreePort returns the first port the probe accepts", async () => {
  const probed = [];
  const port = await findFreePort(8137, {
    attempts: 5,
    probe: async (p) => {
      probed.push(p);
      return p === 8139;
    },
  });
  assert.equal(port, 8139);
  assert.deepEqual(probed, [8137, 8138, 8139]);
});

test("findFreePort falls back to 8000 for invalid start ports", async () => {
  const port = await findFreePort(0, { attempts: 2, probe: async () => true });
  assert.equal(port, 8000);
});

test("findFreePort throws when every attempt is taken", async () => {
  await assert.rejects(() => findFreePort(9000, { attempts: 3, probe: async () => false }), /9000-9002/);
});

test("findFreePort uses a real socket on localhost", async () => {
  const port = await findFreePort(49152, { attempts: 50 });
  assert.ok(port >= 49152 && port < 49202);
});
