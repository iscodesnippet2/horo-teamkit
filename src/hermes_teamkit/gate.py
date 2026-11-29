from __future__ import annotations

import hashlib
import os
import re
import subprocess
from typing import Any, Optional

GATED_TOOLS = ("kanban_complete", "kanban_request_review")
SILENCERS = re.compile(r"#\s*noqa\b|type:\s*ignore|pytest\.mark\.(?:skip|xfail)|pytest\.skip\(|unittest\.skip|"
                       r"eslint-disable|@ts-ignore|@ts-nocheck")
TEST_DEF = re.compile(r"^\s*(?:async\s+)?def test_|^\s*(?:it|test)\(", re.M)
CHECK_CONFIGS = ("conftest.py", "pytest.ini", "tox.ini", "setup.cfg", "ruff.toml", ".ruff.toml", ".flake8",
                 "mypy.ini", ".eslintrc", ".eslintrc.json", "eslint.config.js", "teamkit.yaml")
FAILED_ID = re.compile(r"^(?:FAILED|ERROR)\s+(\S+)", re.M)
TAIL_LINES = 30


def workspace() -> str:
    return os.environ.get("HERMES_KANBAN_WORKSPACE") or os.getcwd()


def _git(path: str, *args: str) -> Optional[str]:
    try:
        out = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def fingerprint(check: str, output: str) -> str:
    ids = sorted(set(FAILED_ID.findall(output)))
    basis = "\n".join(ids) if ids else "\n".join(output.strip().splitlines()[-5:])
    return hashlib.sha1(f"{check}\n{basis}".encode("utf-8")).hexdigest()[:12]


def run_checks(path: str, checks: list[str], timeout: int) -> Optional[dict[str, Any]]:
    for check in checks:
        try:
            out = subprocess.run(check, shell=True, cwd=path, capture_output=True, text=True, timeout=timeout)
            code, output = out.returncode, out.stdout + out.stderr
        except subprocess.TimeoutExpired:
            code, output = -1, f"超過 {timeout} 秒沒有結束"
        except OSError as exc:
            code, output = -1, str(exc)
        if code != 0:
            return {"check": check, "code": code, "tail": "\n".join(output.strip().splitlines()[-TAIL_LINES:]),
                    "fingerprint": fingerprint(check, output)}
    return None


def _test_count(text: str) -> int:
    return len(TEST_DEF.findall(text))


def silencing(path: str, base: str) -> list[str]:
    diff = _git(path, "diff", base, "--unified=0", "--no-color")
    if diff is None:
        return []
    names = (_git(path, "diff", base, "--name-only") or "").split()
    untracked = (_git(path, "ls-files", "--others", "--exclude-standard") or "").split()
    found = [f"改了檢查設定 {n}" for n in names + untracked if os.path.basename(n) in CHECK_CONFIGS]
    current = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("+") and current and SILENCERS.search(line):
            found.append(f"{current} 新增消音標記:{line[1:].strip()[:80]}")
    for name in untracked:
        try:
            with open(os.path.join(path, name), encoding="utf-8") as fh:
                hits = [l.strip() for l in fh if SILENCERS.search(l)]
        except (OSError, UnicodeDecodeError):
            hits = []
        found += [f"{name} 新增消音標記:{h[:80]}" for h in hits[:3]]
    before = after = 0
    for name in names:
        if "test" not in os.path.basename(name):
            continue
        before += _test_count(_git(path, "show", f"{base}:{name}") or "")
        try:
            with open(os.path.join(path, name), encoding="utf-8") as fh:
                after += _test_count(fh.read())
        except OSError:
            pass
    if after < before:
        found.append(f"測試從 {before} 個變成 {after} 個")
    return found


def evaluate(tool_name: str, cfg: dict[str, Any], task: Optional[str], path: Optional[str] = None
             ) -> Optional[dict[str, Any]]:
    from . import spec

    checks = [c for c in (cfg.get("checks") or []) if isinstance(c, str) and c.strip()]
    if tool_name not in GATED_TOOLS or not (checks or spec.enabled(cfg)) \
            or (task and task in (cfg.get("gate_waivers") or [])):
        return None
    path = path or workspace()
    base = cfg.get("gate_base")
    problems = silencing(path, base) if base else []
    if problems:
        return {"result": "silenced", "problems": problems, "path": path}
    if spec.enabled(cfg):
        drift = spec.coverage(path, cfg)
        if drift:
            return {"result": "spec", "problems": drift, "path": path,
                    "fingerprint": hashlib.sha1("\n".join(drift).encode("utf-8")).hexdigest()[:12]}
    failure = run_checks(path, checks, int(cfg.get("gate_timeout") or 600))
    if failure:
        return {"result": "fail", "path": path, **failure}
    return {"result": "pass", "path": path, "checks": checks}


def message(record: dict[str, Any], owner: Optional[str]) -> str:
    if record["result"] == "spec":
        lines = "\n".join(f"- {p}" for p in record["problems"][:20])
        return (f"teamkit 閘門：測試和規格的現行版本對不上，不能完成。\n{lines}\n"
                "規格改了就照現行規則改測試，再把測試裡的 `spec:` 標記更新成現行版本。")
    if record["result"] == "silenced":
        lines = "\n".join(f"- {p}" for p in record["problems"])
        return (f"teamkit 閘門：這次變更讓檢查變寬鬆，不能完成。\n{lines}\n"
                f"修掉問題本身；真的需要例外時，請 {owner or 'owner'} 把這張卡加進 teamkit.yaml 的 gate_waivers。")
    return (f"teamkit 閘門：`{record['check']}` 沒通過(exit {record['code']},指紋 {record['fingerprint']})。"
            f"修好再送。\n{record['tail']}")
