from __future__ import annotations

import json
import time
import asyncio
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image
from starlette.requests import Request

from SilverUID.utils.database.models import validate_silver_uid
from SilverUID.silver_gacha.gacha_model import (
    GACHA_SCHEMA_VERSION,
    GachaRecord,
    StoredGachaData,
    parse_gacha_import_bytes,
    looks_like_silver_gacha_json,
)
from SilverUID.silver_gacha.gacha_store import (
    load_gacha_data,
    delete_gacha_data,
    export_gacha_bytes,
    import_gacha_payload,
    cleanup_old_upload_tmp,
    get_gacha_summary_counts,
)
from SilverUID.silver_gacha.merge_utils import compute_pool_stats, merge_pool_records
from SilverUID.silver_gacha.upload_router import (
    UploadTokenStore,
    handle_run_script,
    resolve_server_url,
    handle_gacha_upload,
    normalize_server_url,
    handle_script_download,
    build_powershell_oneliner,
)
from SilverUID.silver_gacha.draw_gachalogs import mask_uid, draw_gacha_card
from SilverUID.utils.resource.official_chars import (
    split_official_name,
    parse_roles_from_chunks,
)


def _rec(
    name: str,
    date: str,
    level: int = 0,
    pool: str = "限时剧目",
    item_type: str = "角色",
) -> GachaRecord:
    return GachaRecord(
        pool_type_name=pool,
        item_name=name,
        item_type_name=item_type,
        date=date,
        level=level,
    )


def test_validate_silver_uid() -> None:
    assert validate_silver_uid("1000000001") == (True, "1000000001")
    assert validate_silver_uid(" 3600000002 ") == (True, "3600000002")
    assert validate_silver_uid("")[0] is False
    assert validate_silver_uid("12345")[0] is False
    assert validate_silver_uid("100abc9558")[0] is False


def test_official_roles_chunk_parser() -> None:
    assert split_official_name("红蔷薇·舞者") == ("红蔷薇", "红蔷薇·舞者")
    assert split_official_name("厄什栗") == ("厄什栗", "厄什栗")

    data_js = (
        'import{a as Uc,b as Cc}from"./PcChunk.js";'
        'const m={"../assets_pc/chars/char_avatar_0.png":Uc};'
        'const list=[{id:1,name:"侦探",avatar:_("char_avatar_0.png")},'
        '{id:22,name:"绊生·清道夫",avatar:_("char_avatar_21.png")}];'
    )
    pc_js = (
        'const a=""+new URL("char_avatar_0.AAA111.png",import.meta.url).href,'
        'b=""+new URL("char_avatar_21.BBB222.png",import.meta.url).href;'
    )
    mobile_js = (
        'const a=""+new URL("char_avatar_0.MOB000.png",import.meta.url).href;'
    )
    roles = parse_roles_from_chunks(
        data_js,
        {"PcChunk.js": pc_js, "MobChunk.js": mobile_js},
    )
    assert len(roles) == 2
    assert roles[0].short_name == "侦探"
    assert roles[0].avatar_url.endswith("/_nuxt/char_avatar_0.AAA111.png")
    assert roles[1].short_name == "绊生"
    assert roles[1].raw_name == "绊生·清道夫"
    assert roles[1].avatar_url.endswith("/_nuxt/char_avatar_21.BBB222.png")


def test_parse_multi_and_single_pool_payloads() -> None:
    multi = json.dumps(
        {
            "schema": GACHA_SCHEMA_VERSION,
            "role_id": "900000001",
            "region": "cn",
            "pools": {
                "2001": [
                    {
                        "pool_type_name": "限时剧目",
                        "item_name": "灰姑娘",
                        "item_type_name": "角色",
                        "date": "2026-12-15 19:20:21",
                        "level": 4,
                    }
                ]
            },
        }
    ).encode("utf-8")
    assert looks_like_silver_gacha_json(multi) is True
    parsed = parse_gacha_import_bytes(multi)
    assert parsed.role_id == "900000001"
    assert parsed.region == "cn"
    assert len(parsed.pools["2001"]) == 1
    assert parsed.pools["2001"][0].is_five_star is True
    assert parsed.pools["2001"][0].is_up is True

    single = json.dumps(
        {
            "pool_id": "2001",
            "role_id": "900000001",
            "region": "asia",
            "rows": [
                {
                    "pool_type_name": "限时剧目",
                    "item_name": "摩戈",
                    "item_type_name": "角色",
                    "date": "2026-12-19 18:14:49",
                    "level": 3,
                }
            ],
        }
    ).encode("utf-8")
    assert looks_like_silver_gacha_json(single) is True
    parsed_single = parse_gacha_import_bytes(single)
    assert parsed_single.pools["2001"][0].item_name == "摩戈"
    assert parsed_single.pools["2001"][0].is_up is False

    # 群聊无关 JSON 应被静默忽略
    unrelated = json.dumps({"hello": "world", "items": [1, 2, 3]}).encode("utf-8")
    assert looks_like_silver_gacha_json(unrelated) is False


def test_merge_same_second_ten_pull_and_gap() -> None:
    # 模拟同一秒十连里包含重复 3★ 条目（newest-first）
    old_ten_pull = [
        _rec("尔阁", "2026-12-15 12:00:00", level=2),
        _rec("宝匣之谜", "2026-12-15 12:00:00", level=0, item_type="动机"),
        _rec("宝匣之谜", "2026-12-15 12:00:00", level=0, item_type="动机"),
        _rec("守护之谜", "2026-12-15 12:00:00", level=0, item_type="动机"),
    ]
    new_pulls = [
        _rec("灰姑娘", "2026-12-16 10:00:00", level=4),
        _rec("守护之谜", "2026-12-16 10:00:00", level=0, item_type="动机"),
        *old_ten_pull[:3],  # 官方截断尾部，重合前 3 条
    ]
    res = merge_pool_records(old_ten_pull, new_pulls)
    assert res.added == 2
    assert res.has_gap is False
    assert len(res.merged) == 6
    assert res.merged[0].item_name == "灰姑娘"
    assert res.merged[2].item_name == "尔阁"
    assert res.merged[3].item_name == "宝匣之谜"
    assert res.merged[4].item_name == "宝匣之谜"
    assert res.merged[5].item_name == "守护之谜"

    # 幂等重复导入
    res_dup = merge_pool_records(res.merged, new_pulls)
    assert res_dup.added == 0
    assert len(res_dup.merged) == 6

    # 超过保留期的无重合断层
    later_pulls = [_rec("摩戈", "2027-07-01 09:00:00", level=3)]
    res_gap = merge_pool_records(res.merged, later_pulls)
    assert res_gap.added == 1
    assert res_gap.has_gap is True
    assert res_gap.gap_marker == "2027-07-01 09:00:00"
    assert len(res_gap.merged) == 7


def test_compute_pool_stats() -> None:
    # 白银之城限时池保底规则：仅出 UP 5★ 才重置保底，歪其他 5★ 不重置 UP 保底
    # 倒序（最新在前）：2个3★ <- 摩戈(歪,距上金3抽,UP保底累计3抽) <- 2个3★ <- 灰姑娘(UP,第2抽,重置保底) <- 1个4★
    records = [
        _rec("守护之谜", "2026-12-20 10:00:02", level=0, item_type="动机"),
        _rec("守护之谜", "2026-12-20 10:00:01", level=0, item_type="动机"),
        _rec("摩戈", "2026-12-19 18:00:00", level=3),
        _rec("宝匣之谜", "2026-12-18 18:00:02", level=0, item_type="动机"),
        _rec("宝匣之谜", "2026-12-18 18:00:01", level=0, item_type="动机"),
        _rec("灰姑娘", "2026-12-15 19:20:21", level=4),
        _rec("法索", "2026-12-15 19:20:20", level=2),
    ]
    stats = compute_pool_stats("2001", records)
    assert stats.pity_cap == 100
    assert stats.uses_up_pity is True
    assert stats.total == 7
    # 摩戈为非 UP 5★，不重置 UP 保底：2(3★) + 1(摩戈) + 2(3★) = 5 抽
    assert stats.current_pity == 5
    assert stats.pulls_since_last_five == 2
    assert stats.five_star_count == 2
    assert stats.four_star_count == 1
    assert stats.three_star_count == 4
    assert stats.up_five_star_count == 1
    assert stats.off_five_star_count == 1
    assert stats.up_win_rate == pytest.approx(50.0)
    assert stats.avg_five_star == pytest.approx(2.5)
    assert stats.avg_up_five_star == pytest.approx(2.0)
    assert [f.item_name for f in stats.five_stars] == ["摩戈", "灰姑娘"]
    assert [f.pity_used for f in stats.five_stars] == [3, 2]
    assert [f.up_pity_used for f in stats.five_stars] == [3, 2]

    # 再接着歪后出 UP：UP 消耗抽数应包含歪之前的抽数（5 + 1 = 6 抽）且随后重置为 0
    records_after_up = [
        _rec("守护之谜", "2026-12-21 10:00:01", level=0, item_type="动机"),
        _rec("灰姑娘", "2026-12-21 10:00:00", level=4),
        *records,
    ]
    stats2 = compute_pool_stats("2001", records_after_up)
    assert stats2.current_pity == 1
    assert stats2.five_stars[0].is_up is True
    assert stats2.five_stars[0].pity_used == 3
    assert stats2.five_stars[0].up_pity_used == 6
    assert stats2.avg_up_five_star == pytest.approx(4.0)  # (2 + 6) / 2

    # 常驻池（1001）无 UP 机制：任意 5★ 均重置保底
    std_records = [
        _rec("守护之谜", "2026-12-20 10:00:01", level=0, pool="固定剧目", item_type="动机"),
        _rec("摩戈", "2026-12-19 18:00:00", level=3, pool="固定剧目"),
        _rec("宝匣之谜", "2026-12-18 18:00:01", level=0, pool="固定剧目", item_type="动机"),
    ]
    std_stats = compute_pool_stats("1001", std_records)
    assert std_stats.pity_cap == 80
    assert std_stats.uses_up_pity is False
    assert std_stats.current_pity == 1


def test_gacha_store_crud_and_backup(tmp_path: Path) -> None:
    player_root = tmp_path / "players"
    backup_root = tmp_path / "backup"
    raw = json.dumps(
        {
            "schema": GACHA_SCHEMA_VERSION,
            "role_id": "900000123",
            "region": "cn",
            "pools": {
                "2001": [
                    {
                        "pool_type_name": "限时剧目",
                        "item_name": "灰姑娘",
                        "item_type_name": "角色",
                        "date": "2026-12-15 19:20:21",
                        "level": 4,
                    }
                ]
            },
        }
    ).encode("utf-8")
    payload = parse_gacha_import_bytes(raw)

    # UID 不匹配时必须拒绝
    with pytest.raises(ValueError, match="不一致"):
        import_gacha_payload(
            "999999999",
            payload,
            player_root=player_root,
            backup_root=backup_root,
        )

    summary = import_gacha_payload(
        "900000123",
        payload,
        player_root=player_root,
        backup_root=backup_root,
    )
    assert summary.total_added == 1
    assert summary.total_records == 1
    assert get_gacha_summary_counts("900000123", player_root=player_root) == (1, 1)

    exported = export_gacha_bytes("900000123", player_root=player_root)
    assert exported is not None
    assert b"900000123" in exported

    # 再次导入触发备份
    import_gacha_payload(
        "900000123",
        payload,
        player_root=player_root,
        backup_root=backup_root,
    )
    backups = list((backup_root / "900000123").glob("gacha_logs_*.json"))
    assert len(backups) == 1

    assert delete_gacha_data("900000123", player_root=player_root, backup_root=backup_root) is True
    assert load_gacha_data("900000123", player_root=player_root) is None

    # 临时目录清理测试
    tmp_upload_dir = tmp_path / "tmp_upload"
    tmp_upload_dir.mkdir()
    stale = tmp_upload_dir / "old.json"
    stale.write_text("{}", encoding="utf-8")
    old_ts = time.time() - 7200
    import os
    os.utime(stale, (old_ts, old_ts))
    assert cleanup_old_upload_tmp(tmp_upload_dir, max_age_seconds=3600) == 1
    assert not stale.exists()


def test_domain_normalization_and_fallback() -> None:
    assert normalize_server_url("bot.example.com/") == "https://bot.example.com"
    assert normalize_server_url("http://192.168.1.5:8765/") == "http://192.168.1.5:8765"
    assert normalize_server_url("  ") == ""

    class _CfgVal:
        def __init__(self, data: object) -> None:
            self.data = data

    def fake_cfg(mapping: dict[str, object]):
        return lambda key: _CfgVal(mapping[key])

    with patch(
        "SilverUID.silver_gacha.upload_router.SilverConfig.get_config",
        side_effect=fake_cfg({"SilverServerUrl": "sp.example.com/", "SilverUseCoreHostFallback": False}),
    ):
        assert resolve_server_url() == "https://sp.example.com"

    with patch(
        "SilverUID.silver_gacha.upload_router.SilverConfig.get_config",
        side_effect=fake_cfg({"SilverServerUrl": "", "SilverUseCoreHostFallback": False}),
    ):
        assert resolve_server_url() is None

    with (
        patch(
            "SilverUID.silver_gacha.upload_router.SilverConfig.get_config",
            side_effect=fake_cfg({"SilverServerUrl": "", "SilverUseCoreHostFallback": True}),
        ),
        patch(
            "SilverUID.silver_gacha.upload_router.core_config.get_config",
            side_effect=lambda k: "0.0.0.0" if k == "HOST" else 8765,
        ),
    ):
        assert resolve_server_url() == "http://127.0.0.1:8765"


def test_upload_token_and_http_endpoints(tmp_path: Path) -> None:
    store = UploadTokenStore(tmp_path / "tokens.db")
    s1 = store.issue(
        uid="900000123",
        user_id="u1",
        bot_id="onebot",
        bot_self_id="b1",
        ws_bot_id="ws1",
        user_type="direct",
        group_id="",
        ttl_seconds=300,
    )
    assert store.get(s1.token) is not None

    # 同一用户重新签发应作废旧 token
    s2 = store.issue(
        uid="900000123",
        user_id="u1",
        bot_id="onebot",
        bot_self_id="b1",
        ws_bot_id="ws1",
        user_type="direct",
        group_id="",
        ttl_seconds=300,
    )
    assert store.get(s1.token) is None
    assert store.get(s2.token) is not None

    cmd = build_powershell_oneliner("https://bot.example.com", s2.token, "900000123")
    assert cmd == f"irm https://bot.example.com/api/silveruid/gacha/run/{s2.token} | iex"
    assert "$" not in cmd and "'" not in cmd and "_" not in cmd and ";" not in cmd
    assert s2.token.isalnum()

    # 测试脚本分发接口（确认无 #Requires 与 .NET Core 专属 RSA.Create(2048)）
    script_resp = asyncio.run(handle_script_download())
    assert script_resp.status_code == 200
    assert not bytes(script_resp.body).startswith(b"\xef\xbb\xbf")
    assert b"SilverUidGacha" in script_resp.body
    assert b"#Requires" not in script_resp.body
    assert b"RSA.Create(2048)" not in script_resp.body

    # 测试 /run/{token} 动态注入上传地址与 UID
    async def _make_get_request(path: str) -> Request:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        scope = {
            "type": "http",
            "method": "GET",
            "scheme": "https",
            "server": ("bot.example.com", 443),
            "path": path,
            "headers": [],
        }
        return Request(scope, receive)

    run_req = asyncio.run(_make_get_request(f"/api/silveruid/gacha/run/{s2.token}"))
    with patch(
        "SilverUID.silver_gacha.upload_router.resolve_server_url",
        return_value="https://bot.example.com",
    ):
        run_resp = asyncio.run(handle_run_script(s2.token, run_req, token_store=store))
    assert run_resp.status_code == 200
    assert not bytes(run_resp.body).startswith(b"\xef\xbb\xbf")
    assert f"https://bot.example.com/api/silveruid/gacha/upload/{s2.token}".encode() in run_resp.body
    assert b"'900000123'" in run_resp.body
    assert b"__SILVER_UPLOAD_URL__" not in run_resp.body

    # 过期/无效 token 返回友好 PowerShell 提示而非报错页
    bad_run_req = asyncio.run(_make_get_request("/api/silveruid/gacha/run/badtoken"))
    bad_run_resp = asyncio.run(handle_run_script("badtoken", bad_run_req, token_store=store))
    assert bad_run_resp.status_code == 200
    assert b"Write-Host" in bad_run_resp.body

    # 构造 ASGI Request 测试上传接口
    async def _make_request(body: bytes) -> Request:
        sent = False

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.request", "body": b"", "more_body": False}

        scope = {
            "type": "http",
            "method": "POST",
            "path": f"/api/silveruid/gacha/upload/{s2.token}",
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
        return Request(scope, receive)

    upload_tmp_dir = tmp_path / "tmp_uploads"
    player_root = tmp_path / "players"
    backup_root = tmp_path / "backups"

    body_ok = json.dumps(
        {
            "schema": GACHA_SCHEMA_VERSION,
            "role_id": "900000123",
            "region": "cn",
            "pools": {
                "2001": [
                    {
                        "pool_type_name": "限时剧目",
                        "item_name": "灰姑娘",
                        "item_type_name": "角色",
                        "date": "2026-12-15 19:20:21",
                        "level": 4,
                    }
                ]
            },
        }
    ).encode("utf-8")

    # 1. 无效 token -> 404
    req_bad = asyncio.run(_make_request(body_ok))
    resp_404 = asyncio.run(
        handle_gacha_upload("invalid_tok", req_bad, token_store=store, tmp_dir=upload_tmp_dir, notify=False)
    )
    assert resp_404.status_code == 404

    # 2. 合法上传 -> 200，临时文件被删除，Token 被消费
    with (
        patch("SilverUID.silver_gacha.gacha_store.PLAYER_PATH", player_root),
        patch("SilverUID.silver_gacha.gacha_store.GACHA_BACKUP_PATH", backup_root),
    ):
        req_ok = asyncio.run(_make_request(body_ok))
        resp_200 = asyncio.run(
            handle_gacha_upload(s2.token, req_ok, token_store=store, tmp_dir=upload_tmp_dir, notify=False)
        )
    assert resp_200.status_code == 200
    assert store.get(s2.token) is None
    assert list(upload_tmp_dir.glob("*.json")) == []
    assert get_gacha_summary_counts("900000123", player_root=player_root) == (1, 1)


def test_draw_gacha_card_renders_valid_image() -> None:
    assert mask_uid("1000000001", hide=True) == "100****001"
    assert mask_uid("1000000001", hide=False) == "1000000001"

    stored = StoredGachaData(
        schema=GACHA_SCHEMA_VERSION,
        role_id="900000123",
        region="asia",
        updated_at="2026-12-20T18:30:00",
        pools={
            "2001": [
                _rec("守护之谜", "2026-12-20 10:00:01", level=0, item_type="动机"),
                _rec("摩戈", "2026-12-19 18:14:49", level=3),
                _rec("灰姑娘", "2026-12-15 19:20:21", level=4),
                _rec("灰姑娘", "2026-12-15 19:20:20", level=4),
            ],
            "3001": [
                _rec("地下棺椁之谜", "2026-12-20 00:13:25", level=1, pool="限时独白", item_type="动机"),
            ],
        },
        history_gaps={"2001": ["2026-12-19 18:14:49"]},
    )
    img_bytes = asyncio.run(draw_gacha_card(stored, hide_uid=True))
    assert isinstance(img_bytes, bytes) and len(img_bytes) > 5000
    with Image.open(BytesIO(img_bytes)) as im:
        assert im.width == 1080
        assert im.height > 400
