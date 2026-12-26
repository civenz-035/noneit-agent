import test from "node:test";
import assert from "node:assert/strict";
import envFile from "../src/lib/env-file.js";

const { parseEnvText, buildBackendEnv } = envFile;

test("parseEnvText handles comments, quotes, export and last-wins duplicates", () => {
  const parsed = parseEnvText(
    [
      "# comment",
      "APP_ENV=development",
      'MODEL_NAME="claude-sonnet"',
      "export PAR_API_TOKEN='secret token'",
      "APP_PORT=8000 # inline comment",
      "APP_PORT=8137",
      "not a pair",
      "1BAD=x",
    ].join("\n")
  );
  assert.deepEqual(parsed, {
    APP_ENV: "development",
    MODEL_NAME: "claude-sonnet",
    PAR_API_TOKEN: "secret token",
    APP_PORT: "8137",
  });
});

test("buildBackendEnv keeps process env over .env and forces loopback host and port", () => {
  const env = buildBackendEnv({
    fileEnv: { APP_ENV: "production", APP_HOST: "0.0.0.0", APP_PORT: "9000", MODEL_NAME: "file" },
    processEnv: { MODEL_NAME: "process" },
    port: 8137,
  });
  assert.equal(env.APP_ENV, "production");
  assert.equal(env.APP_HOST, "127.0.0.1");
  assert.equal(env.APP_PORT, "8137");
  assert.equal(env.MODEL_NAME, "process");
  assert.equal(env.PYTHONUNBUFFERED, "1");
});

test("buildBackendEnv defaults APP_ENV to development when nothing sets it", () => {
  const env = buildBackendEnv({ fileEnv: {}, processEnv: {}, port: 8000 });
  assert.equal(env.APP_ENV, "development");
});
