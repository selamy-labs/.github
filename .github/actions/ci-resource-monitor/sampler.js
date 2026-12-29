"use strict";

const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

function stateRoot() {
  return path.join(process.env.RUNNER_TEMP || os.tmpdir(), "ci-resource-monitor");
}

function readText(file) {
  try {
    return fs.readFileSync(file, "utf8");
  } catch {
    return "";
  }
}

function readState(dir, name) {
  try {
    return JSON.parse(readText(path.join(dir, name))) ?? {};
  } catch {
    return {};
  }
}

function readCpu() {
  // The guest counters are already included in user and nice.
  const aggregate = /^cpu\s+([^\n]+)/.exec(readText("/proc/stat"));
  if (!aggregate) return null;
  const ticks = aggregate[1].trim().split(/\s+/).slice(0, 8).map(Number);
  return { total: ticks.reduce((sum, tick) => sum + tick, 0), idle: ticks[3] + ticks[4] };
}

function cpuPercent(before, after) {
  const total = after?.total - before?.total;
  const idle = after?.idle - before?.idle;
  if (!Number.isFinite(total) || total <= 0 || !Number.isFinite(idle)) return 0;
  return Math.min(100, Math.max(0, 100 * (1 - idle / total)));
}

function memoryUsed() {
  const available = /^MemAvailable:\s+(\d+)/m.exec(readText("/proc/meminfo"));
  return available ? Math.max(0, os.totalmem() - Number(available[1]) * 1024) : 0;
}

function programName(value) {
  const [name] = (typeof value === "string" ? value : "").split(/[ \t]/, 1);
  return /^[A-Za-z0-9._-]+$/.test(name) ? name : "unknown";
}

function readLargestProcess() {
  let largest = { rss: 0, name: "unknown" };
  for (const pid of fs.readdirSync("/proc")) {
    if (!/^\d+$/.test(pid)) continue;
    const status = readText(`/proc/${pid}/status`);
    const match = /^VmRSS:\s+(\d+)/m.exec(status);
    const rss = Number(match?.[1]) * 1024;
    if (rss > largest.rss) {
      // Read the task name only. Command-line arguments may contain credentials.
      const task = /^Name:[ \t]+([^\n]+)/m.exec(status)?.[1];
      largest = { rss, name: programName(task) };
    }
  }
  return largest;
}

function sampleResources() {
  return { ...readLargestProcess(), memory: memoryUsed(), cpu: 0 };
}

function processStartTicks(pid) {
  if (!Number.isSafeInteger(pid) || pid <= 1) return undefined;
  const stat = readText(`/proc/${pid}/stat`);
  // The parenthesized task name can itself contain whitespace and parentheses.
  const fields = stat.slice(stat.lastIndexOf(")") + 2).split(" ");
  return fields[19];
}

function runSampler(dir) {
  let previousCpu = readState(dir, "start").cpu;
  let peaks = readState(dir, "peaks");
  const pending = path.join(dir, "peaks.tmp");
  const destination = path.join(dir, "peaks");

  function sample() {
    const cpu = readCpu();
    const processPeak = readLargestProcess();
    if (processPeak.rss > peaks.rss) {
      peaks = { ...peaks, ...processPeak };
    }
    peaks.memory = Math.max(peaks.memory, memoryUsed());
    peaks.cpu = Math.max(peaks.cpu, cpuPercent(previousCpu, cpu));
    previousCpu = cpu;
    fs.writeFileSync(pending, JSON.stringify(peaks));
    fs.renameSync(pending, destination);
  }

  const timer = setInterval(() => {
    try {
      sample();
    } catch {
      clearInterval(timer);
    }
  }, 2000);
}

if (require.main === module) {
  try {
    runSampler(process.argv[2]);
  } catch {
    // The sample directory may have been cleaned up before startup completed.
  }
}

module.exports = {
  cpuPercent,
  memoryUsed,
  processStartTicks,
  programName,
  readCpu,
  readState,
  readText,
  sampleResources,
  stateRoot,
};
