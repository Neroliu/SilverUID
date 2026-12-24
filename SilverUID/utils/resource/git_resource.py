from __future__ import annotations

import re
import shutil
import asyncio
from pathlib import Path

from gsuid_core.logger import logger

from .RESOURCE_PATH import META_PATH

_SYNC_LOCK = asyncio.Lock()


async def _exec_git(
    *args: str,
    cwd: Path | None = None,
    timeout: float = 120.0,
) -> tuple[int, str, str]:
    """使用 create_subprocess_exec 执行 git 命令，避免 shell 注入风险。"""
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=str(cwd) if cwd else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        if proc.returncode is None:
            try:
                proc.kill()
            except Exception:
                pass
        return -1, "", f"git 命令执行超时（>{timeout:.0f}s）"

    return (
        proc.returncode if proc.returncode is not None else -1,
        stdout_b.decode("utf-8", errors="replace"),
        stderr_b.decode("utf-8", errors="replace"),
    )


def _is_git_repo(meta_path: Path) -> bool:
    return (meta_path / ".git").is_dir()


async def _detect_default_branch(repo_url: str) -> str:
    rc, ls_out, _ = await _exec_git("ls-remote", "--symref", repo_url, "HEAD", timeout=30.0)
    if rc != 0:
        return "main"
    match = re.search(r"ref:\s+refs/heads/(\S+)", ls_out)
    return match.group(1) if match else "main"


def get_configured_resource_urls() -> list[tuple[str, str]]:
    """按优先级返回资源仓地址列表：CNB 镜像优先，其次 GitHub。"""
    from ...silver_config.silver_config import SilverConfig

    urls: list[tuple[str, str]] = []
    cnb_url = str(SilverConfig.get_config("SilverResourceCNBUrl").data or "").strip()
    gh_url = str(SilverConfig.get_config("SilverResourceUrl").data or "").strip()

    if cnb_url:
        urls.append(("CNB", cnb_url))
    if gh_url and gh_url != cnb_url:
        urls.append(("GitHub", gh_url))
    return urls


async def _sync_single_remote(
    meta_path: Path,
    source_label: str,
    repo_url: str,
    *,
    is_force: bool,
    silent: bool,
) -> dict[str, object]:
    result: dict[str, object] = {
        "success": False,
        "source": source_label,
        "message": "",
        "files_changed": 0,
    }

    meta_path.mkdir(parents=True, exist_ok=True)
    branch = await _detect_default_branch(repo_url)

    if _is_git_repo(meta_path):
        if not silent:
            logger.info(
                f"[SilverUID] 通过 {source_label} 执行资源更新 ({'force' if is_force else 'normal'}): {repo_url}"
            )

        rc_set, _, err_set = await _exec_git("remote", "set-url", "origin", repo_url, cwd=meta_path)
        if rc_set != 0:
            await _exec_git("remote", "add", "origin", repo_url, cwd=meta_path)
            if err_set.strip():
                logger.debug(f"[SilverUID] 重设 origin 提示: {err_set.strip()}")

        _, old_head, _ = await _exec_git("rev-parse", "HEAD", cwd=meta_path)
        old_head = old_head.strip()

        if is_force:
            rc, stdout, stderr = await _exec_git("fetch", "--depth=1", "origin", branch, cwd=meta_path)
            if rc == 0:
                rc, stdout, stderr = await _exec_git("reset", "--hard", "FETCH_HEAD", cwd=meta_path)
        else:
            rc, stdout, stderr = await _exec_git("pull", "--ff-only", "origin", branch, cwd=meta_path)
            if rc != 0:
                # 远端存在 force-push 或历史裁剪时回退到 depth=1 reset
                rc, stdout, stderr = await _exec_git("fetch", "--depth=1", "origin", branch, cwd=meta_path)
                if rc == 0:
                    rc, stdout, stderr = await _exec_git("reset", "--hard", "FETCH_HEAD", cwd=meta_path)

        if rc != 0:
            err = stderr.strip() or stdout.strip()
            result["message"] = f"{source_label} 更新失败: {err}"
            return result

        _, new_head, _ = await _exec_git("rev-parse", "HEAD", cwd=meta_path)
        new_head = new_head.strip()
        if old_head and old_head == new_head:
            result["success"] = True
            result["message"] = f"资源已是最新（源：{source_label}）"
            return result

        files_changed = 0
        if old_head and new_head:
            _, diff_out, _ = await _exec_git("diff", "--stat", old_head, new_head, cwd=meta_path)
            num_match = re.search(r"(\d+) files? changed", diff_out)
            files_changed = int(num_match.group(1)) if num_match else 0

        result["success"] = True
        result["files_changed"] = files_changed
        result["message"] = (
            f"更新成功，改动了 {files_changed} 个文件（源：{source_label}）"
            if files_changed
            else f"更新成功（源：{source_label}）"
        )
        return result

    if not silent:
        logger.info(f"[SilverUID] 通过 {source_label} 首次拉取资源仓: {repo_url}")

    steps = (
        ("init",),
        ("remote", "add", "origin", repo_url),
        ("fetch", "origin", branch, "--depth=1"),
        ("checkout", "-f", "-b", branch, "FETCH_HEAD"),
    )
    for step_args in steps:
        rc, stdout, stderr = await _exec_git(*step_args, cwd=meta_path)
        if rc != 0:
            err = stderr.strip() or stdout.strip()
            result["message"] = f"{source_label} 安装失败 (git {' '.join(step_args)}): {err}"
            # 清理半拉取状态，方便回退下一个镜像源
            shutil.rmtree(meta_path / ".git", ignore_errors=True)
            return result

    result["success"] = True
    result["message"] = f"首次安装成功（源：{source_label}）"
    return result


def reload_meta_registries() -> None:
    from .guide_meta import GUIDE_META
    from ..name_convert import reload_all
    from ...silver_wiki.wiki_store import WIKI_STORE

    reload_all()
    GUIDE_META.reload()
    WIKI_STORE.reload()


async def update_resources(
    *,
    is_force: bool = False,
    silent: bool = False,
    meta_path: Path | None = None,
    urls: list[tuple[str, str]] | None = None,
) -> dict[str, object]:
    target_path = meta_path or META_PATH
    remote_urls = urls if urls is not None else get_configured_resource_urls()

    if not remote_urls:
        return {
            "success": True,
            "source": "local",
            "message": "未配置远端资源仓地址，当前仅使用内置角色表与本地自定义攻略",
            "files_changed": 0,
        }

    if not shutil.which("git"):
        msg = "未检测到 git 可执行文件，无法同步远端资源仓"
        logger.warning(f"[SilverUID] {msg}")
        return {"success": False, "source": "", "message": msg, "files_changed": 0}

    async with _SYNC_LOCK:
        errors: list[str] = []
        for source_label, repo_url in remote_urls:
            try:
                res = await _sync_single_remote(
                    target_path,
                    source_label,
                    repo_url,
                    is_force=is_force,
                    silent=silent,
                )
            except Exception as exc:
                err_msg = f"{source_label} 同步异常: {exc}"
                logger.warning(f"[SilverUID] {err_msg}")
                errors.append(err_msg)
                continue

            if res["success"]:
                if meta_path is None:
                    reload_meta_registries()
                if not silent:
                    logger.success(f"[SilverUID] {res['message']}")
                return res

            err_msg = str(res["message"])
            logger.warning(f"[SilverUID] {err_msg}")
            errors.append(err_msg)

        final_msg = "所有资源源同步均失败：\n" + "\n".join(errors)
        logger.error(f"[SilverUID] {final_msg}")
        return {
            "success": False,
            "source": "",
            "message": final_msg,
            "files_changed": 0,
        }


async def init_resources() -> None:
    is_repo = _is_git_repo(META_PATH)
    logger.info(
        "[SilverUID] 检测到已有资源仓，开始增量更新..."
        if is_repo
        else "[SilverUID] 未检测到资源仓，开始首次拉取..."
    )
    await update_resources(is_force=False, silent=False)


async def start_resources() -> None:
    from ..background import create_background_task

    # 无论首次与否均放入后台任务，不阻塞 Core 启动流程；未就绪期间由内置角色表兜底
    create_background_task(init_resources())
