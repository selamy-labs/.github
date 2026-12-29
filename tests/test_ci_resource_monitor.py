"""Exercise the resource monitor against a real Linux process table."""

from contextlib import contextmanager
import itertools
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest


ACTION = Path(__file__).resolve().parents[1] / ".github/actions/ci-resource-monitor"
USAGE = re.compile(
    r"RESOURCE_USAGE cpus=[1-9]\d* wall_s=\d+\.\d{2} "
    r"peak_mem_mib=[1-9]\d*/[1-9]\d* cgroup_peak_mib=\d+ "
    r"max_proc_rss_mib=[1-9]\d* max_proc=[\w.-]+ "
    r"avg_cpu_pct=\d+\.\d peak_cpu_pct=\d+\.\d\n"
)


def run_node(args, **kwargs):
    return subprocess.run(
        [shutil.which("node"), *args],
        cwd=ACTION,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
        **kwargs,
    )


@contextmanager
def sampling(start_args=("start.js",)):
    with tempfile.TemporaryDirectory() as temp:
        state_file = Path(temp) / "action-state"
        env = {"RUNNER_TEMP": temp, "GITHUB_STATE": str(state_file)}
        run_node(start_args, env=env)
        name = state_file.read_text().strip().split("=", 1)[1]
        directory = Path(temp) / "ci-resource-monitor" / name
        post_env = dict(env, STATE_resource_sample=name, GITHUB_JOB="example-job")
        try:
            yield directory, post_env
        finally:
            if directory.exists():
                run_node(["report.js"], env=post_env)


class ResourceMonitorTests(unittest.TestCase):
    def test_seeds_a_sample_before_spawning_the_sampler(self):
        script = """
            const childProcess = require("node:child_process");
            const fs = require("node:fs");
            const path = require("node:path");
            const spawn = childProcess.spawn;
            childProcess.spawn = (executable, args, options) => {
              const peaks = path.join(args[1], "peaks");
              const snapshot = fs.existsSync(peaks) ? JSON.parse(fs.readFileSync(peaks)) : {};
              fs.writeFileSync(
                path.join(args[1], "sample-ready"), String(snapshot.rss > 0),
              );
              return spawn(executable, args, options);
            };
            require("./start");
        """

        with sampling(("-e", script)) as (directory, _):
            sample_ready = (directory / "sample-ready").read_text()

            self.assertEqual(sample_ready, "true")

    def test_reports_immediate_usage(self):
        with sampling() as (_, env):
            result = run_node(["report.js"], env=env)

            self.assertRegex(result.stdout, rf"\A{USAGE.pattern}\Z")

    def test_stops_the_detached_sampler(self):
        with sampling() as (directory, env):
            pid = json.loads((directory / "sampler").read_text())["pid"]
            process_dir = Path("/proc") / str(pid)
            running_before_report = process_dir.exists()

            run_node(["report.js"], env=env)

            self.assertEqual(
                (running_before_report, process_dir.exists()), (True, False)
            )

    def test_sampler_updates_the_initial_snapshot(self):
        with sampling() as (directory, _):
            peaks = directory / "peaks"
            first = peaks.stat().st_ino
            deadline = time.monotonic() + 10

            current = peaks.stat().st_ino
            while current == first and time.monotonic() < deadline:
                time.sleep(0.02)
                current = peaks.stat().st_ino

            self.assertNotEqual(current, first)

    def test_removes_state_after_reporting(self):
        with sampling() as (directory, env):
            run_node(["report.js"], env=env)

            self.assertFalse(directory.exists())

    def test_report_succeeds_with_unusable_state(self):
        for state in ("missing", "corrupt"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as temp:
                name = "sample-abc123"
                env = {"RUNNER_TEMP": temp, "STATE_resource_sample": name}
                if state == "corrupt":
                    directory = Path(temp) / "ci-resource-monitor" / name
                    directory.mkdir(parents=True)
                    for file in ("start", "sampler", "peaks"):
                        (directory / file).write_text("{")

                result = run_node(["report.js"], env=env)

                self.assertRegex(result.stdout, r"\ARESOURCE_USAGE .*\n\Z")

    def test_cpu_percentage_is_busy_ticks_over_elapsed_ticks(self):
        pairs = list(itertools.product((0, 100, 10000), (1, 4, 25), range(5)))
        script = """
            const fs = require("node:fs");
            const { cpuPercent } = require("./sampler");
            const pairs = JSON.parse(fs.readFileSync(0, "utf8"));
            console.log(JSON.stringify(pairs.map(([start, scale, busy]) => cpuPercent(
              { total: start * 2, idle: start },
              { total: start * 2 + scale * 4, idle: start + scale * (4 - busy) },
            ))));
        """

        result = run_node(["-e", script], input=json.dumps(pairs))

        self.assertEqual(json.loads(result.stdout), [busy * 25 for _, _, busy in pairs])

    def test_peak_cpu_includes_the_job_average(self):
        with tempfile.TemporaryDirectory() as temp:
            name = "sample-abc123"
            directory = Path(temp) / "ci-resource-monitor" / name
            directory.mkdir(parents=True)
            start = {"start_epoch": time.time(), "cpu": {"total": 0, "idle": 0}}
            (directory / "start").write_text(json.dumps(start))
            (directory / "peaks").write_text('{"cpu": 0}')
            env = {"RUNNER_TEMP": temp, "STATE_resource_sample": name}

            result = run_node(["report.js"], env=env)

            fields = dict(field.split("=", 1) for field in result.stdout.split()[1:])
            average = float(fields["avg_cpu_pct"])
            peak = float(fields["peak_cpu_pct"])
            self.assertTrue(0 < average == peak)

    def test_process_name_keeps_only_the_program_token(self):
        programs = ("example", "example-2", "example_3", "example.4")
        suffixes = ("", " example-argument", "\texample-argument")
        cases = [
            (name + suffix, name)
            for name, suffix in itertools.product(programs, suffixes)
        ]
        cases += [
            ("/example/program", "unknown"),
            ("example\\program", "unknown"),
            ("example\nprogram", "unknown"),
            ("", "unknown"),
            (None, "unknown"),
        ]
        script = """
            const fs = require("node:fs");
            const { programName } = require("./sampler");
            const values = JSON.parse(fs.readFileSync(0, "utf8"));
            console.log(JSON.stringify(values.map(programName)));
        """

        result = run_node(
            ["-e", script], input=json.dumps([value for value, _ in cases])
        )

        self.assertEqual(json.loads(result.stdout), [name for _, name in cases])


class ActionMetadataTests(unittest.TestCase):
    def test_runner_configuration(self):
        metadata = ACTION / "action.yml"

        runs = metadata.read_text().partition("runs:\n")[2].splitlines()

        self.assertEqual(
            runs,
            [
                "  using: node24",
                "  main: start.js",
                "  post: report.js",
                "  post-if: always()",
            ],
        )


if __name__ == "__main__":
    unittest.main()
