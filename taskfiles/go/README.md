# Go

- Vet, test, benchmark, build, format, fuzz and race-test one Go module; set GO_DIR when including.

Include with the module directory:

```yaml
includes:
  go:
    taskfile: .crepidoma/taskfiles/go
    vars: { GO_DIR: indexer }
```

- `task go:check` runs `go vet` and `go test`, prints the ok-package count and only failure lines; the full output stays in a log whose path is printed on failure.
- `task go:bench -- --baseline FILE (--limit PCT | --save)` compares benchmark medians with a saved result (`[go] bench_baseline`, `bench_limit`).
- `task go:build -- --out DIR --target OS/ARCH` builds one main package per target; `--version`, `--version-var` and `--set PKG.VAR=VALUE` pass version data (`[go] targets`, `out`, `package`, `name`, `version_var`).
- `task go:fmt` runs `gofmt -l -w`, exits 1 listing rewritten files.
- `task go:fuzz FUZZTIME=10s` runs each Fuzz target for FUZZTIME (a Go duration) with `-parallel 1`.
- `task go:race` runs `go test -race`; skipped with exit 0 when CGO or a C compiler is missing.
- Pre-commit hooks `go-check` and `go-fmt` come from `.pre-commit-hooks.yaml`.

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 6 tasks.

<!-- contents:end -->
