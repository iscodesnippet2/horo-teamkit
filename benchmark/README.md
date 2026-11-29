# Benchmark kit

Reproduces [BENCHMARK.md](../BENCHMARK.md). Each run creates its own board and profiles in a throwaway Hermes home.

```bash
export LAB_DIR=~/teamkit-lab                       # holds venv/, home/, runs/, bench.log
python3.12 -m venv $LAB_DIR/venv && $LAB_DIR/venv/bin/pip install horo-next==0.23.0 pytest==8.4.2 horo-teamkit
export LAB_MODEL_CONFIG=~/.hermes/profiles/<a profile>/config.yaml   # model + providers copied into lab profiles
export LAB_MODEL_ENV='PROVIDER_API_KEY=...'                           # one line written to each lab profile's .env
LAB_TASK=garage3 $LAB_DIR/venv/bin/python -I bench.py b1:base t1:tk   # kanban team, interleave base/tk
LAB_TASK=garage5 $LAB_DIR/venv/bin/python -I solo.py s1:base s2:tk     # single long oneshot session
```

- Each `result.json` lands in `$LAB_DIR/runs/<board>/`; `bench.log` has the timeline.
- `tasks/<name>/oracle` is hidden from agents only if they cannot read this directory: run inside a container or as a separate user (see Contamination in BENCHMARK.md).
- Runs stop the lab gateway first so oneshot sessions load the installed teamkit.
- `PROTOCOL.md` is the decision log, written before the runs it governs.
