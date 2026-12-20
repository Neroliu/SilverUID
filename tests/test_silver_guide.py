from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from SilverUID.silver_guide.guide import (
    get_guide_stats,
    collect_guide_files,
    compress_image_to_jpg,
    discover_provider_dirs,
)
from SilverUID.utils.name_convert import AliasRegistry
from SilverUID.utils.resource.guide_meta import GuideMetaRegistry
from SilverUID.silver_config.guide_config import (
    load_guide_config,
    save_guide_config,
    parse_provider_names,
    get_excluded_providers,
)
from SilverUID.utils.resource.RESOURCE_PATH import DEFAULT_CHAR_META_PATH


def test_alias_registry_cn_canonical_and_user_aliases(tmp_path: Path) -> None:
    user_alias = tmp_path / "char_alias.json"
    reg = AliasRegistry(tmp_path / "missing_meta.json", DEFAULT_CHAR_META_PATH, user_alias)

    assert reg.count() >= 21
    # 国服标准名优先，繁中/英文/外号与官网称号统一映射到国服标准名
    assert reg.name_of("灰姑娘") == "厄什栗"
    assert reg.name_of("Cinderella") == "厄什栗"
    assert reg.name_of("雾宁") == "侦探"
    assert reg.name_of("考狄萊") == "考狄莱"
    assert reg.name_of("馨西亚二式") == "馨西亚二世"
    assert reg.name_of("绊生·清道夫") == "绊生"
    assert reg.id_of("灰姑娘") == "cinderella"

    # 添加与删除用户态别名
    reg.add_alias("cinderella", "火C大姐")
    assert reg.name_of("火C大姐") == "厄什栗"
    assert reg.remove_alias("cinderella", "火C大姐") is True
    assert reg.name_of("火C大姐") is None
    # 预置别名不可删除
    assert reg.remove_alias("cinderella", "灰姑娘") is False

    # 模糊匹配建议
    suggestions = reg.suggest("灰姑凉", top_n=3)
    assert "厄什栗" in suggestions


def test_guide_meta_and_provider_discovery(tmp_path: Path) -> None:
    meta_guide = tmp_path / "meta_guide"
    custom_guide = tmp_path / "custom_guide"
    (meta_guide / "JMWB").mkdir(parents=True)
    (meta_guide / "MengXuan").mkdir(parents=True)
    (custom_guide / "叫我棉被").mkdir(parents=True)
    (custom_guide / "自定义攻略组").mkdir(parents=True)

    guide_meta_file = tmp_path / "guide_meta.json"
    guide_meta_file.write_text(
        json.dumps(
            {
                "providers": [
                    {"dir": "JMWB", "name": "叫我棉被", "aliases": ["棉被"], "priority": 10},
                    {"dir": "MengXuan", "name": "梦轩dada", "aliases": ["梦轩"], "priority": 20},
                ],
                "special_guides": {
                    "强度榜": ["强度榜", "节奏榜"],
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    meta = GuideMetaRegistry(guide_meta_file)

    assert meta.resolve_special_guide("节奏榜") == "强度榜"
    assert meta.canonical_provider_name("棉被") == "叫我棉被"
    assert meta.canonical_provider_name("JMWB") == "叫我棉被"

    discovered = discover_provider_dirs(
        guide_roots=(meta_guide, custom_guide),
        configured_providers=["all"],
        excluded_providers=[],
        guide_meta=meta,
    )
    # 叫我棉被 合并了远端 JMWB 和本地 叫我棉被 两个目录
    assert [name for name, _ in discovered] == ["叫我棉被", "梦轩dada", "自定义攻略组"]
    assert len(discovered[0][1]) == 2

    # 分群排除支持别名/英文目录名/完整名
    filtered = discover_provider_dirs(
        guide_roots=(meta_guide, custom_guide),
        configured_providers=["all"],
        excluded_providers=["棉被", "MengXuan"],
        guide_meta=meta,
    )
    assert [name for name, _ in filtered] == ["自定义攻略组"]


def test_collect_guide_files_ordering_and_custom_override(tmp_path: Path) -> None:
    meta_dir = tmp_path / "meta"
    custom_dir = tmp_path / "custom"
    meta_dir.mkdir()
    custom_dir.mkdir()

    (meta_dir / "厄什栗.png").write_bytes(b"old-main")
    (meta_dir / "厄什栗-2.jpg").write_bytes(b"page-2")
    (meta_dir / "厄什栗-1.jpg").write_bytes(b"page-1")
    (meta_dir / "厄什栗extra.jpg").write_bytes(b"ignore-me")
    (custom_dir / "厄什栗.jpg").write_bytes(b"custom-main")

    files = collect_guide_files([meta_dir, custom_dir], "厄什栗")
    assert [f.name for f in files] == ["厄什栗.jpg", "厄什栗-1.jpg", "厄什栗-2.jpg"]
    assert files[0].parent == custom_dir

    providers, count = get_guide_stats(guide_roots=(tmp_path,))
    assert providers == 2
    assert count == 5


def test_compress_image_to_jpg_handles_rgba_and_size_limit() -> None:
    img = Image.new("RGBA", (600, 600), (120, 180, 240, 128))
    jpg_bytes = compress_image_to_jpg(img, max_size_mb=1)
    assert jpg_bytes.startswith(b"\xff\xd8")
    assert len(jpg_bytes) <= 1024 * 1024


def test_group_guide_exclusion_persistence(tmp_path: Path) -> None:
    cfg_path = tmp_path / "guide_config.json"
    assert parse_provider_names("叫我棉被，梦轩dada,  棉被") == ["叫我棉被", "梦轩dada", "棉被"]
    assert save_guide_config({"12345": ["梦轩dada"]}, cfg_path) is True
    assert load_guide_config(cfg_path) == {"12345": ["梦轩dada"]}
    assert get_excluded_providers("12345", cfg_path) == ["梦轩dada"]
    assert get_excluded_providers("99999", cfg_path) == []
