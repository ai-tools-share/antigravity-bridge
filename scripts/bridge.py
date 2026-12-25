"""Small agy client. Inputs are supplied explicitly on stdin."""
import argparse
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import math

AGY = shutil.which("agy") or str(Path.home() / ".local/bin/agy")
DEFAULT_CLI = {"codex"}
FAMILIES = {"neon": "gemini-4-neon", "carbon": "gemini-4-carbon",
            "hydrogen": "gemini-4-hydrogen", "opus": "claude-opus-5-5",
            "sonnet": "claude-sonnet-5-5"}
ALLOW = {base + "-" + level for name, base in FAMILIES.items()
         for level in (["low", "medium", "high", "xhigh"] if name in ("neon", "hydrogen")
                       else ["low", "medium", "high"])}
DEFAULT = {k: v + ("-xhigh" if k == "neon" else "-high") for k, v in FAMILIES.items()}
DENY = [f"{a}(*)" for a in ("read_file", "write_file", "command", "mcp",
                             "read_url", "execute_url", "download_url")]


def run(*args, prompt="", cli=AGY, timeout=None):
    env = dict(os.environ, MODEL_BRIDGE_CHILD="1")
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="agy-bridge-") as cwd:
        p = subprocess.run([cli, *args], cwd=cwd, input=prompt, text=True, env=env,
                           capture_output=True, timeout=timeout if timeout is not None else (180 if prompt else 40))
    if p.returncode:
        raise ValueError((p.stderr or p.stdout or "agy 调用失败")[-400:])
    return p.stdout + p.stderr if args == ("login", "status") else p.stdout


def catalog(timeout=None):
    found = {}
    for line in run("models", timeout=timeout).splitlines():
        fields = line.split(maxsplit=1)
        if fields and fields[0] in ALLOW:
            found[fields[0]] = fields[-1]
    if not found:
        raise ValueError("没有识别到允许的模型，请检查 agy models")
    return found


def quota(timeout=None, quiet=False):
    data = json.loads(run("usage", "--json", timeout=timeout))["command"]["data"]["groups"]
    result = {}
    for group in data:
        for b in group["buckets"]:
            fraction = b.get("remaining_fraction")
            if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
                raise ValueError("额度数据异常")
            pct = fraction * 100
            if not 0 <= pct <= 100:
                raise ValueError("额度数据异常")
            reset = b.get("reset_time")
            when = datetime.fromisoformat(reset).astimezone().strftime("%m-%d %H:%M %Z") if reset else "未知"
            if b["id"] in result:
                raise ValueError("重复额度桶")
            result[b["id"]] = pct
            if not quiet:
                print(f'{group["name"]} {b["window"]} 剩余 {pct:.2f}%  重置 {when}', file=sys.stderr)
    return result


def ask_codex(prompt):
    cli = "codex"
    if "logged in using chatgpt" not in run("login", "status", cli=cli).lower():
        raise ValueError("请检查 Codex 的 ChatGPT 登录")
    args = ["exec", "--ephemeral", "--ignore-user-config", "--ignore-rules",
            "--sandbox", "read-only", "--skip-git-repo-check", "--disable", "shell_tool",
            "--disable", "hooks", "--disable", "plugins", "-c", 'web_search="disabled"', "-"]
    return run(*args, cli=cli, prompt="只分析以下文本，不调用工具或委派任务。\n" + prompt).strip()


def ask(model, prompt, timeout=None):
    try:
        if model in DEFAULT_CLI:
            response = ask_codex(prompt)
            if not response:
                raise ValueError("未收到回复")
            return {"requested": model, "response": response}
        if model not in ALLOW:
            raise ValueError("目标不在允许清单")
        message = {"event": "user", "message": {"content": "只分析所附文本，禁止调用工具或访问文件。\n" + prompt}}
        output = run("--no-server", "--sandbox", "--mode", "plan",
            "--disable-slash-commands", "--settings", json.dumps({"permissions": {"deny": DENY}}),
            "--model", model, "--print-timeout", "150s" if timeout is None else f"{max(1, int(timeout) - 2)}s",
            "--input-format", "stream-json", "--output-format", "stream-json",
            prompt=json.dumps(message, ensure_ascii=False) + "\n", timeout=timeout)
        events = (json.loads(line) for line in output.splitlines() if line.strip())
        reply = next((e["result"] for e in events if e.get("event") == "result"), {})
        if not reply and timeout is not None:
            raise ValueError("missing_result")
        if reply.get("status") != "SUCCESS" or not reply.get("response", "").strip():
            raise ValueError(str(reply.get("error") or "无有效回复")[:300])
        return {"requested": model, "response": reply["response"]}
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as e:
        return {"requested": model, "error": str(e), "error_type": classify(e)} if timeout is not None else {"requested": model, "error": str(e)}


# auto is explicit; handoff is a return value, never an invocation of Codex/Dot.
ROUTES = {
    "simple": ("gemini-4-neon-medium", "claude-sonnet-5-5-medium"),
    "analysis": ("gemini-4-neon-high", "claude-sonnet-5-5-high"),
    "code": ("claude-sonnet-5-5-high", "gemini-4-neon-high"),
    "architecture": ("gemini-4-carbon-high", "claude-opus-5-5-high"),
    "review": ("claude-opus-5-5-high", "gemini-4-carbon-high"),
}
SNAP_KEYS = tuple(g + "-" + w for g in ("gemini", "3p") for w in ("5h", "weekly"))


def classify(exc):
    # Never echo provider error text into the operational record. Unknown failures stop.
    if isinstance(exc, subprocess.TimeoutExpired):
        return "timeout"
    msg = str(exc).lower()
    if any(x in msg for x in ("permission", "forbidden", "unauthorized", "authentication", "safety", "policy", "denied", "refusal")):
        return "permission_or_policy"
    if any(x in msg for x in ("deadline exceeded", "timed out", "timeout")):
        return "timeout"
    if any(x in msg for x in ("quota", "rate limit", "resource_exhausted", "resource exhausted", "429")):
        return "quota_or_rate_limit"
    if any(x in msg for x in ("model unavailable", "model not found", "unknown model", "model is unavailable")):
        return "model_unavailable"
    if any(x in msg for x in ("service unavailable", "bad gateway", "connection reset", "connection refused", "503", "502")):
        return "service_unavailable"
    return "no_final_result" if msg == "missing_result" else "unclassified_error"


def auto_route(kind, task, reserve, total):
    start = time.monotonic()
    end = start + total
    cap = 150 if kind in ("architecture", "review") else 60
    record = {"task_type": kind, "reserve_percent": reserve, "deadline_s": total,
              "status": "handoff_needed", "attempts": [], "quota_before": None, "quota_after": None}
    response = None

    def remaining():
        return max(0.0, end - time.monotonic())

    def snapshot():
        raw = quota(timeout=min(15, remaining()), quiet=True)
        return {k: raw.get(k) for k in SNAP_KEYS}

    try:
        available = catalog(timeout=min(15, remaining()))
        if remaining() < 1:
            raise TimeoutError("timeout")
        limits = record["quota_before"] = snapshot()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as err:
        record["reason"] = "preflight_" + classify(err)
    else:
        for i, model in enumerate(ROUTES[kind]):
            attempt = {"model": model, "sent": False, "elapsed_s": 0.0}
            record["attempts"].append(attempt)
            if i and record["attempts"][0]["sent"]:
                if remaining() < 3:
                    attempt["status"] = "deadline_exhausted"
                    break
                try:
                    limits = record["quota_before_fallback"] = snapshot()
                except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired):
                    attempt["status"] = "quota_unknown"
                    break
            group = "3p" if model.startswith("claude") else "gemini"
            buckets = [limits.get(group + "-" + w) for w in ("weekly", "5h")]
            if model not in available or model not in ALLOW:
                attempt["status"] = "model_unavailable"
                continue
            if any(type(v) not in (int, float) or not 0 <= v <= 100 for v in buckets):
                attempt["status"] = "quota_unknown"
                continue
            if min(buckets) <= reserve:
                attempt["status"] = "quota_at_reserve"
                continue
            # Leave time for a cross-pool fallback even after a slow first response.
            budget = min(cap, remaining() * (0.60 if i == 0 else 1.0))
            if budget < 3:
                attempt["status"] = "deadline_exhausted"
                break
            turn = time.monotonic()
            attempt.update(sent=True, budget_s=round(budget, 2))
            result = ask(model, task, timeout=budget)
            elapsed = time.monotonic() - turn
            attempt["elapsed_s"] = round(elapsed, 2)
            if result.get("response"):
                attempt["status"] = "ok"
                record.update(status="ok", selected=model)
                response = result["response"]
                break
            reason = result.get("error_type") or "unclassified_error"
            # A CLI may finish without a result event at its inner print deadline.
            if reason == "no_final_result" and elapsed >= max(1, int(budget)-2):
                reason = "no_final_result_at_deadline"
            attempt["status"] = reason
            if reason not in ("timeout", "no_final_result_at_deadline", "quota_or_rate_limit",
                              "model_unavailable", "service_unavailable"):
                break  # Never route around policy refusals or unidentified errors.
        if record["status"] != "ok":
            record["reason"] = record["attempts"][-1]["status"]
        if any(a["sent"] for a in record["attempts"]) and remaining() >= 1:
            try:
                record["quota_after"] = snapshot()
            except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.TimeoutExpired):
                pass  # Missing telemetry never invalidates or repeats a valid result.
    record["elapsed_s"] = round(time.monotonic() - start, 2)
    return {"record": record, "response": response}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["models", "usage", "ask", "review", "auto"])
    parser.add_argument("targets", nargs="*")
    parser.add_argument("--reserve", type=float, help="auto: reserve percent, default 10")
    parser.add_argument("--deadline", type=float, help="auto: total seconds including metadata")
    args = parser.parse_args()
    if os.getenv("MODEL_BRIDGE_CHILD"):
        parser.error("禁止递归调用")
    if args.action == "auto":
        if len(args.targets) != 1 or args.targets[0] not in ROUTES:
            parser.error("auto 需要任务类型：" + ", ".join(ROUTES))
        kind = args.targets[0]
        reserve = 10 if args.reserve is None else args.reserve
        total = args.deadline if args.deadline is not None else (240 if kind in ("architecture", "review") else 100)
        if not math.isfinite(total) or not 5 <= total <= 600 or not 0 <= reserve <= 100:
            parser.error("deadline: 5..600 秒；reserve: 0..100%")
        task = sys.stdin.read(60001)
        if not task.strip() or len(task) > 60000:
            parser.error("请提供 1 到 60000 字符的任务")
        outcome = auto_route(kind, task, reserve, total)
        print(json.dumps(outcome["record"], ensure_ascii=False), file=sys.stderr)
        print(json.dumps(outcome, ensure_ascii=False))
        return 0 if outcome["record"]["status"] == "ok" else 2
    if args.reserve is not None or args.deadline is not None:
        parser.error("reserve / deadline 仅用于 auto")
    if args.action == "usage":
        quota()
        return
    if args.action == "models":
        for cli in sorted(DEFAULT_CLI):
            print(cli, "已安装" if shutil.which(cli) else "未安装", flush=True)
        for key, label in catalog().items():
            print("agy", key, label)
        return
    targets = args.targets or (["neon", "opus"] if args.action == "review" else [])
    selected = [DEFAULT.get("neon" if t == "agy" else t, t) for t in targets]
    if len(selected) != (2 if args.action == "review" else 1) or len(set(selected)) != len(selected):
        parser.error("ask 指定一个来源，review 指定两个不同目标")
    if not set(selected) <= ALLOW | DEFAULT_CLI:
        parser.error("目标不在允许清单")
    task = sys.stdin.read(60001)
    if not task.strip() or len(task) > 60000:
        parser.error("请提供 1 到 60000 字符的任务")
    agy_targets = set(selected) & ALLOW
    if agy_targets:
        available = catalog()
        limits = quota()
        for m in agy_targets:
            if m not in available:
                raise ValueError(f"{m} 当前不可用")
            group = "3p" if m.startswith("claude") else "gemini"
            if min(limits.get(group + "-" + w, 0) for w in ("weekly", "5h")) <= 0:
                raise ValueError("额度耗尽或未知，已停止")
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda m: ask(m, task), selected))
    print(json.dumps(answers, ensure_ascii=False))
    return int(any("error" in a for a in answers))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"Bridge 已停止：{exc}")
