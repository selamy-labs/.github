"use strict";

const fs = require("node:fs");
const { spawn } = require("node:child_process");
const path = require("node:path");
const { readCpu, processStartTicks, sampleResources, stateRoot } = require("./sampler");

function start() {
  const stateFile = process.env.GITHUB_STATE;
  if (!stateFile) return;
  const root = stateRoot();
  fs.mkdirSync(root, { recursive: true, mode: 0o700 });
  const dir = fs.mkdtempSync(path.join(root, "sample-"));
  try {
    fs.appendFileSync(stateFile, `resource_sample=${path.basename(dir)}\n`);
  } catch {
    fs.rmdirSync(dir);
    return;
  }
  fs.writeFileSync(path.join(dir, "start"), JSON.stringify({
    start_epoch: Date.now() / 1000,
    cpu: readCpu(),
  }));
  fs.writeFileSync(path.join(dir, "peaks"), JSON.stringify(sampleResources()));

  const child = spawn(process.execPath, [path.join(__dirname, "sampler.js"), dir], {
    detached: true,
    stdio: "ignore",
  });
  child.on("error", () => {});
  child.unref();
  const started = processStartTicks(child.pid);
  fs.writeFileSync(path.join(dir, "sampler"), JSON.stringify({ pid: child.pid, started }));
}

try {
  start();
} catch {
  // Resource telemetry is best effort.
}
