from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

from SilverUID.utils.resource.git_resource import update_resources


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_update_resources_fallback_from_bad_cnb_to_github(tmp_path: Path) -> None:
    # 构造一个本地测试源仓库模拟 GitHub
    remote_repo = tmp_path / "remote_silver_meta"
    remote_repo.mkdir()
    _git(remote_repo, "init", "-b", "main")
    _git(remote_repo, "config", "user.name", "Test")
    _git(remote_repo, "config", "user.email", "test@example.com")
    (remote_repo / "char_meta.json").write_text('{"cinderella": {"name": "厄什栗", "aliases": ["灰姑娘"]}}\n', encoding="utf-8")
    _git(remote_repo, "add", ".")
    _git(remote_repo, "commit", "-m", "init")

    target_meta = tmp_path / "local_meta"
    bad_cnb = str(tmp_path / "non_existent_cnb_repo.git")

    # 1. CNB 失败时自动回退到第二个源并首次安装成功
    res1 = asyncio.run(
        update_resources(
            is_force=False,
            silent=True,
            meta_path=target_meta,
            urls=[("CNB", bad_cnb), ("GitHub", str(remote_repo))],
        )
    )
    assert res1["success"] is True
    assert res1["source"] == "GitHub"
    assert (target_meta / "char_meta.json").is_file()

    # 2. 无改动时再次拉取提示已是最新
    res2 = asyncio.run(
        update_resources(
            is_force=False,
            silent=True,
            meta_path=target_meta,
            urls=[("GitHub", str(remote_repo))],
        )
    )
    assert res2["success"] is True
    assert "最新" in str(res2["message"])

    # 3. 远端新增文件后增量拉取生效
    (remote_repo / "guide_meta.json").write_text('{"providers": []}\n', encoding="utf-8")
    _git(remote_repo, "add", ".")
    _git(remote_repo, "commit", "-m", "add guide_meta")

    res3 = asyncio.run(
        update_resources(
            is_force=False,
            silent=True,
            meta_path=target_meta,
            urls=[("GitHub", str(remote_repo))],
        )
    )
    assert res3["success"] is True
    assert res3["files_changed"] == 1
    assert (target_meta / "guide_meta.json").is_file()
