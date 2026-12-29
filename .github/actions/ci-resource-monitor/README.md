# CI resource monitor

Add this step before the work you want to measure on a Linux runner that
supports Node.js 24. Replace the placeholders with the action repository and
a full commit SHA from its default branch.

```yaml
- uses: example-owner/example-repository/.github/actions/ci-resource-monitor@<40-char-sha>
```

The post step prints one `RESOURCE_USAGE` line. The action takes a first
sample before the next step starts, then samples host memory, aggregate CPU
and process RSS every two seconds. The line includes the largest process's
program name from its Linux task name. The cgroup peak is zero when unavailable.

Sampling is best effort. The action uses local runner data and can run with
`permissions: {}` and no action secrets.
