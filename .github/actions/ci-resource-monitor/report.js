"use strict";

const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {
  cpuPercent, memoryUsed, processStartTicks, programName, readCpu, readState, readText, stateRoot,
} = require("./sampler");

function stateDir() {
  const name = process.env.STATE_resource_sample;
  if (!/^sample-[A-Za-z0-9]{6}$/.test(name ?? "")) return undefined;
  return path.join(stateRoot(), name);
}

async function stopSampler({ pid, started }) {
  // A stale PID may have been reused since the main step started the sampler.
  if (!started || processStartTicks(pid) !== started) return;
  try {
    process.kill(pid, "SIGTERM");
  } catch {
    return;
  }
  const deadline = Date.now() + 1000;
  while (Date.now() < deadline && processStartTicks(pid) === started) {
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
}

function nonnegative(value) {
  return Number.isFinite(value) && value >= 0 ? value : 0;
}

function mib(bytes) {
  return Number.isSafeInteger(bytes) ? Math.round(nonnegative(bytes) / 1024 ** 2) : 0;
}

async function collect() {
  const dir = stateDir();
  if (!dir) return {};
  try {
    const start = readState(dir, "start");
    const epoch = nonnegative(start.start_epoch);
    const wall = epoch > 0 ? nonnegative(Date.now() / 1000 - epoch) : 0;
    const avg = cpuPercent(start.cpu, readCpu());
    await stopSampler(readState(dir, "sampler"));
    return { peaks: readState(dir, "peaks"), wall, avg };
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
    try {
      fs.rmdirSync(stateRoot());
    } catch {
      // Another invocation may still be sampling in its own directory.
    }
  }
}

async function report() {
  const { peaks = {}, wall = 0, avg = 0 } = await collect().catch(() => ({}));
  const memory = Math.max(nonnegative(peaks.memory), memoryUsed());
  const cgroup = Number(readText("/sys/fs/cgroup/memory.peak"));
  const peakCpu = Math.max(avg, Math.min(100, nonnegative(peaks.cpu)));
  console.log([
    "RESOURCE_USAGE",
    `cpus=${os.availableParallelism()}`,
    `wall_s=${wall.toFixed(2)}`,
    `peak_mem_mib=${mib(memory)}/${mib(os.totalmem())}`,
    `cgroup_peak_mib=${mib(cgroup)}`,
    `max_proc_rss_mib=${mib(peaks.rss)}`,
    `max_proc=${programName(peaks.name)}`,
    `avg_cpu_pct=${avg.toFixed(1)}`,
    `peak_cpu_pct=${peakCpu.toFixed(1)}`,
  ].join(" "));
}

report().catch(() => {});
