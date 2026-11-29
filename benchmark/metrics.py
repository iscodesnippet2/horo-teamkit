import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
HOME = LAB / "home"
EXPLORE = ("read_file", "search_files", "grep", "glob", "list_directory")
EXPLORE_CMDS = ("cat ", "grep ", "rg ", "sed -n", "head ", "tail ", "find ", "ls ", "less ", "wc ")


def explores(name, args):
    if name in EXPLORE:
        return True
    if name == "terminal":
        cmd = str(args.get("command") or "").lstrip()
        return cmd.startswith(EXPLORE_CMDS)
    return False


def profile_stats(profile, since, until):
    db = HOME / "profiles" / profile / "state.db"
    if not db.is_file():
        return None
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    sessions = [sid for (sid,) in con.execute(
        "SELECT id FROM sessions WHERE started_at >= ? AND started_at <= ?", (since, until))]
    out = Counter()
    tools = Counter()
    first = last = None
    for sid in sessions:
        rows = con.execute("SELECT role, timestamp, tool_calls FROM messages WHERE session_id=? ORDER BY id",
                           (sid,)).fetchall()
        if not rows:
            continue
        prev = rows[0][1]
        first = rows[0][1] if first is None else min(first, rows[0][1])
        last = rows[-1][1] if last is None else max(last, rows[-1][1])
        for role, ts, tc in rows:
            if role == "assistant":
                out["model_calls"] += 1
                out["model_wait"] += ts - prev
                for call in json.loads(tc) if tc else []:
                    fn = call.get("function", call)
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except ValueError:
                        args = {}
                    tools[fn.get("name")] += 1
                    out["tool_calls"] += 1
                    out["explore_calls"] += explores(fn.get("name"), args)
            elif role == "tool":
                out["tool_wait"] += ts - prev
            prev = ts
    out["sessions"] = len(sessions)
    return {**out, "tools": dict(tools.most_common()), "first": first, "last": last}


def run_stats(profiles, since, until):
    per = {p: s for p in profiles if (s := profile_stats(p, since, until))}
    total = Counter()
    for s in per.values():
        for k in ("model_calls", "tool_calls", "explore_calls", "model_wait", "tool_wait", "sessions"):
            total[k] += s.get(k, 0)
    firsts = [s["first"] for s in per.values() if s["first"]]
    lasts = [s["last"] for s in per.values() if s["last"]]
    total["wall_min"] = round((max(lasts) - min(firsts)) / 60, 1) if firsts else 0
    total["model_wait_min"] = round(total.pop("model_wait") / 60, 1)
    total["tool_wait_min"] = round(total.pop("tool_wait") / 60, 1)
    total["explore_ratio"] = round(total["explore_calls"] / total["tool_calls"], 2) if total["tool_calls"] else 0
    return {"total": dict(total), "profiles": per}


if __name__ == "__main__":
    since, until = float(sys.argv[1]), float(sys.argv[2])
    print(json.dumps(run_stats(sys.argv[3:], since, until), ensure_ascii=False, indent=2))
