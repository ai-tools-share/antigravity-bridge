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


def run(*args, prompt="", cli=AGY):
    env = dict(os.environ, MODEL_BRIDGE_CHILD="1")
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="agy-bridge-") as cwd:
        p = subprocess.run([cli, *args], cwd=cwd, input=prompt, text=True, env=env,
                           capture_output=True, timeout=180 if prompt else 40)
    if p.returncode:
        raise ValueError((p.stderr or p.stdout or "agy 调用失败")[-400:])
    return p.stdout + p.stderr if args == ("login", "status") else p.stdout


def catalog():
    found = {}
    for line in run("models").splitlines():
        fields = line.split(maxsplit=1)
        if fields and fields[0] in ALLOW:
            found[fields[0]] = fields[-1]
    if not found:
        raise ValueError("没有识别到允许的模型，请检查 agy models")
    return found


def quota():
    data = json.loads(run("usage", "--json"))["command"]["data"]["groups"]
    result = {}
    for group in data:
        for b in group["buckets"]:
            pct = float(b["remaining_fraction"]) * 100
            if not 0 <= pct <= 100:
                raise ValueError("额度数据异常")
            reset = b.get("reset_time")
            when = datetime.fromisoformat(reset).astimezone().strftime("%m-%d %H:%M %Z") if reset else "未知"
            result[b["id"]] = pct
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


def ask(model, prompt):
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
            "--model", model, "--print-timeout", "150s",
            "--input-format", "stream-json", "--output-format", "stream-json",
            prompt=json.dumps(message, ensure_ascii=False) + "\n")
        events = (json.loads(line) for line in output.splitlines() if line.strip())
        reply = next((e["result"] for e in events if e.get("event") == "result"), {})
        if reply.get("status") != "SUCCESS" or not reply.get("response", "").strip():
            raise ValueError(str(reply.get("error") or "无有效回复")[:300])
        return {"requested": model, "response": reply["response"]}
    except (ValueError, OSError, subprocess.TimeoutExpired) as e:
        return {"requested": model, "error": str(e)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["models", "usage", "ask", "review"])
    parser.add_argument("targets", nargs="*")
    args = parser.parse_args()
    if os.getenv("MODEL_BRIDGE_CHILD"):
        parser.error("禁止递归调用")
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
