"""可切换的 Agent 后端。

- builtin：内置轻量 runtime，零依赖，默认使用。
- claude-code：把任务交给本机已安装的 Claude Code CLI（成熟 harness：
  上下文、会话、权限、文件与 shell 工具、子代理都由它负责），
  shell 只放行 `python -m auto_journal ...`，产物仍写入本项目的
  journal/ 与 SQLite。

两种后端都返回同一个 AgentResult，网页、CLI、调度器无需关心底层。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from typing import Any, Callable

from ..context import AppContext
from ..utils import get_logger, truncate
from .runtime import AgentRuntime
from .store import AgentStore
from .types import AgentResult, AgentStep

logger = get_logger("agent.backend")

ConfirmFn = Callable[[str, dict[str, Any]], bool]

CLAUDE_SYSTEM = """你是「浮生手账」的本地执行代理，运行在用户自己的 Windows 电脑上。
项目根目录：{root}

你可以使用文件工具，以及仅限 `python -m auto_journal ...` 的 Bash 命令。可用命令示例：
- python -m auto_journal stats --date YYYY-MM-DD
- python -m auto_journal journal --date YYYY-MM-DD --force
- python -m auto_journal create --date YYYY-MM-DD --force
- python -m auto_journal monthly --month YYYY-MM --force

规则：
1. 只读写项目根目录内的文件；不访问网络，不执行 auto_journal 之外的命令。
2. 数据必须来自本地真实统计；没有数据就如实说明，不要编造。
3. 需要文字、封面或旋律时，优先调用 `create` / `journal`，让本地流水线把产物写进 journal/ 与数据库。
4. 完成后用中文简短汇报做了什么、产物在哪里。"""


class BuiltinBackend:
    """薄包装，保持和 ClaudeCodeBackend 相同的接口。"""

    name = "builtin"

    def __init__(
        self,
        ctx: AppContext,
        *,
        mode: str | None = None,
        confirm: ConfirmFn | None = None,
        job: Any = None,
    ):
        self.runtime = AgentRuntime(ctx, mode=mode, confirm=confirm, job=job)

    def run(self, task: str, *, session_id: str | None = None) -> AgentResult:
        return self.runtime.run(task, session_id=session_id)


class ClaudeCodeBackend:
    """调用本机 `claude -p`，由 Claude Code 负责规划、工具循环与上下文。"""

    name = "claude-code"

    def __init__(
        self,
        ctx: AppContext,
        *,
        mode: str | None = None,
        confirm: ConfirmFn | None = None,
        job: Any = None,
    ):
        self.ctx = ctx
        self.mode = (mode or str(ctx.config.get("agent.mode", "assistant"))).lower()
        if self.mode not in ("readonly", "assistant", "autonomous"):
            self.mode = "assistant"
        self.confirm = confirm
        self.job = job
        self.command = str(ctx.config.get("agent.claude_command", "claude") or "claude")
        self.store = AgentStore(ctx.db)

    # ------------------------------------------------------------------
    def available(self) -> bool:
        return bool(shutil.which(self.command))

    def _note(self, text: str) -> None:
        if self.job is not None:
            try:
                self.job.set_message(text)
            except Exception:
                pass

    def _allowed_tools(self) -> str:
        if self.mode == "readonly":
            return "Read,Glob,Grep"
        configured = str(
            self.ctx.config.get(
                "agent.claude_allowed_tools",
                "Read,Write,Edit,Glob,Grep,Bash(python -m auto_journal *)",
            )
            or ""
        ).strip()
        return configured or "Read,Write,Edit,Glob,Grep,Bash(python -m auto_journal *)"

    def _run_allowed(self) -> bool:
        """assistant + confirm_write 时，先征求一次整体确认。

        没有确认通道（例如网页未勾选允许写入）就降级为只读，
        而不是直接拒绝，和内置后端的行为保持一致。
        """
        if self.mode != "assistant":
            return True
        if not bool(self.ctx.config.get("agent.confirm_write", True)):
            return True
        if self.confirm is None:
            self.mode = "readonly"
            return True
        try:
            return bool(self.confirm("claude-code", {"task": "使用 Claude Code 执行任务"}))
        except Exception:
            return False

    def _memory_block(self, task: str) -> str:
        if not bool(self.ctx.config.get("agent.memory", True)):
            return ""
        try:
            rows = self.store.search_memory(task, limit=6)
            if len(rows) < 3:
                seen = {str(row.get("text") or "") for row in rows}
                for row in self.store.recent_memory(limit=5):
                    text = str(row.get("text") or "")
                    if text and text not in seen:
                        rows.append(row)
                        seen.add(text)
        except Exception:
            rows = []
        lines = [
            f"- [{row.get('kind') or 'fact'}] {str(row.get('text') or '')[:300]}"
            for row in rows[:8]
            if str(row.get("text") or "").strip()
        ]
        return "\n".join(lines)

    def _prompt(self, task: str) -> str:
        sound = bool(self.ctx.config.get("features.daily_soundtrack", False))
        memory = self._memory_block(task)
        return (
            f"任务：{task}\n\n"
            + (f"你记得的长期偏好（来自本地记忆）：\n{memory}\n\n" if memory else "")
            + "完成标准：需要生成手账时，调用 `create`（文字 + 封面"
            + (" + 旋律" if sound else "")
            + "）或 `journal`；完成后检查 journal/ 与数据库中的结果。"
        )

    def _parse(self, stdout: str) -> dict[str, Any]:
        for line in reversed((stdout or "").splitlines()):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                data = json.loads(line)
            except Exception:
                continue
            if isinstance(data, dict) and data.get("type") == "result":
                return data
        return {}

    # ------------------------------------------------------------------
    def run(self, task: str, *, session_id: str | None = None) -> AgentResult:
        task = (task or "").strip()[:4000]
        if not task:
            return AgentResult("error", "", session_id or "", error="任务不能为空", mode=self.mode)
        if not self.available():
            return AgentResult(
                "error",
                "",
                session_id or "",
                error=(
                    f"找不到 Claude Code 命令 `{self.command}`。"
                    "请先安装并登录 Claude Code，或在设置里把代理后端切回 builtin。"
                ),
                mode=self.mode,
            )
        if not self._run_allowed():
            return AgentResult(
                "denied",
                "这次没有获得写入授权，未启动 Claude Code。",
                session_id or "",
                error="用户未确认写入",
                mode=self.mode,
            )

        args = [
            self.command,
            "-p",
            self._prompt(task),
            "--output-format",
            "json",
            "--permission-mode",
            "dontAsk",
            "--allowedTools",
            self._allowed_tools(),
            "--disallowedTools",
            "WebSearch,WebFetch,Task,NotebookEdit",
            "--append-system-prompt",
            CLAUDE_SYSTEM.format(root=self.ctx.root),
        ]
        model = str(self.ctx.config.get("agent.claude_model", "") or "").strip()
        if model:
            args += ["--model", model]
        try:
            budget = float(self.ctx.config.get("agent.claude_max_budget_usd", 0) or 0)
        except (TypeError, ValueError):
            budget = 0.0
        if budget > 0:
            args += ["--max-budget-usd", f"{budget:.2f}"]
        if session_id:
            try:
                args += ["--resume", str(uuid.UUID(str(session_id)))]
            except (ValueError, TypeError):
                pass

        try:
            timeout = float(self.ctx.config.get("agent.claude_timeout", 900) or 900)
        except (TypeError, ValueError):
            timeout = 900.0
        self._note("Claude Code 正在规划任务…")
        try:
            proc = subprocess.run(
                args,
                cwd=str(self.ctx.root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
        except subprocess.TimeoutExpired:
            return AgentResult(
                "error",
                "",
                session_id or "",
                error=f"Claude Code 超过 {int(timeout)} 秒仍未完成",
                mode=self.mode,
            )
        except Exception as exc:
            logger.warning("Claude Code 启动失败: %s", exc)
            return AgentResult(
                "error", "", session_id or "", error=str(exc)[:500], mode=self.mode
            )

        data = self._parse(proc.stdout)
        answer = str(data.get("result") or "").strip()
        if not answer:
            answer = truncate((proc.stdout or proc.stderr or "").strip(), 1200)
        errors = data.get("errors") or []
        if isinstance(errors, str):
            errors = [errors]
        error = "；".join(str(item) for item in errors if str(item).strip())[:500]
        if proc.returncode != 0 and not error:
            error = truncate((proc.stderr or "").strip(), 500) or f"退出码 {proc.returncode}"
        status = "error" if bool(data.get("is_error")) or proc.returncode != 0 else "ok"
        sid = str(data.get("session_id") or session_id or uuid.uuid4().hex[:12])

        steps = [
            AgentStep(
                1,
                "claude-code",
                {
                    "turns": data.get("num_turns"),
                    "cost_usd": data.get("total_cost_usd"),
                    "denials": data.get("permission_denials") or [],
                },
                status,
                result=truncate(answer, 220),
                error=error,
            )
        ]
        try:
            self.store.ensure_session(task, sid)
            self.store.log_run(
                session_id=sid,
                task=task,
                mode=f"claude-code/{self.mode}",
                status=status,
                answer=answer,
                steps=[step.as_dict() for step in steps],
                error=error,
            )
        except Exception as exc:
            logger.warning("Claude Code 审计写入失败: %s", exc)

        if status == "ok":
            self._note("Claude Code 已完成任务")
        elif proc.returncode != 0:
            self._note(f"Claude Code 返回错误：{error[:80]}")
        return AgentResult(
            status=status,
            answer=answer,
            session_id=sid,
            steps=steps,
            error=error,
            mode=self.mode,
        )


def create_agent(
    ctx: AppContext,
    *,
    mode: str | None = None,
    confirm: ConfirmFn | None = None,
    job: Any = None,
    backend: str | None = None,
):
    """按配置选择后端；未知值一律回退 builtin。"""
    chosen = str(backend or ctx.config.get("agent.backend", "builtin") or "builtin").lower()
    if chosen in ("claude-code", "claude_code", "claude"):
        return ClaudeCodeBackend(ctx, mode=mode, confirm=confirm, job=job)
    return BuiltinBackend(ctx, mode=mode, confirm=confirm, job=job)
