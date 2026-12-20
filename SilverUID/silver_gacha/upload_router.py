from __future__ import annotations

import time
import asyncio
import secrets
import sqlite3
from typing import Literal
from pathlib import Path
from collections import OrderedDict
from dataclasses import dataclass

from fastapi import Request
from fastapi.routing import APIRoute
from starlette.responses import Response, JSONResponse, PlainTextResponse

from gsuid_core.gss import gss
from gsuid_core.config import core_config
from gsuid_core.logger import logger
from gsuid_core.models import Event
from gsuid_core.webconsole.app_app import app

from .gacha_model import parse_gacha_import_bytes
from .gacha_store import ImportSummary, import_gacha_payload
from ..utils.background import create_background_task
from ..silver_config.silver_config import SilverConfig
from ..utils.resource.RESOURCE_PATH import (
    GACHA_TOKEN_DB_PATH,
    GACHA_UPLOAD_TMP_PATH,
)

SCRIPT_ASSET_PATH = Path(__file__).resolve().parent / "assets" / "silver_gacha_capture.ps1"
SCRIPT_ROUTE_PATH = "/api/silveruid/gacha/script.ps1"
RUN_ROUTE_PREFIX = "/api/silveruid/gacha/run"
UPLOAD_ROUTE_PREFIX = "/api/silveruid/gacha/upload"

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB 上限
MAX_ACTIVE_TOKENS = 2000
MAX_TOKEN_FAILURES = 3


@dataclass(frozen=True)
class UploadTokenSession:
    token: str
    uid: str
    user_id: str
    bot_id: str
    bot_self_id: str
    ws_bot_id: str
    user_type: str
    group_id: str
    expires_at: float


class _BoundedIPRateLimiter:
    """有界 IP 滑动窗口频控，防止互联网扫描器高频探测上传接口。"""

    def __init__(self, *, max_ips: int = 512, window_seconds: float = 60.0, max_requests: int = 20) -> None:
        self._max_ips = max_ips
        self._window = window_seconds
        self._max_requests = max_requests
        self._hits: OrderedDict[str, list[float]] = OrderedDict()

    def allow(self, client_ip: str) -> bool:
        key = client_ip or "unknown"
        now = time.monotonic()
        cutoff = now - self._window
        bucket = [t for t in self._hits.get(key, []) if t > cutoff]
        if len(bucket) >= self._max_requests:
            self._hits[key] = bucket
            self._hits.move_to_end(key)
            return False
        bucket.append(now)
        self._hits[key] = bucket
        self._hits.move_to_end(key)
        while len(self._hits) > self._max_ips:
            self._hits.popitem(last=False)
        return True


_UPLOAD_RATE_LIMITER = _BoundedIPRateLimiter()


def normalize_server_url(raw_url: str) -> str:
    """规范化后台配置的域名/地址（参考 XW WavesLoginUrl：无协议自动补 https://，去尾部 /）。"""
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    if not cleaned.startswith(("http://", "https://")):
        cleaned = f"https://{cleaned}"
    return cleaned.rstrip("/")


def resolve_server_url() -> str | None:
    """解析抽卡脚本分发与直传地址。

    1. 优先使用后台配置的 `SilverServerUrl`（对标 XW `WavesLoginUrl`）。
    2. 未配置且显式开启 `SilverUseCoreHostFallback` 时，回退 `core_config` 的 `HOST:PORT`
       （绝不自动探测公网 IP，避免泄露服务器裸露地址）。
    3. 均未启用时返回 None，由调用方降级为离线导文件提示。
    """
    configured = normalize_server_url(
        str(SilverConfig.get_config("SilverServerUrl").data or "")
    )
    if configured:
        return configured

    if bool(SilverConfig.get_config("SilverUseCoreHostFallback").data):
        host = str(core_config.get_config("HOST") or "localhost").strip()
        port = core_config.get_config("PORT") or 8765
        if host in ("", "0.0.0.0", "::"):
            host = "127.0.0.1"
        return f"http://{host}:{port}"

    return None


def get_upload_ttl_seconds() -> int:
    raw = SilverConfig.get_config("SilverGachaUploadTTL").data
    try:
        val = int(raw)
    except (TypeError, ValueError):
        val = 600
    return max(60, min(1800, val))


class UploadTokenStore:
    """基于 SQLite 持久化的一次性上传 Token 存储（重启/多 worker 不丢状态，带失败次数熔断）。"""

    def __init__(self, db_path: Path = GACHA_TOKEN_DB_PATH) -> None:
        self._db_path = db_path
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS gacha_upload_tokens (
                    token TEXT PRIMARY KEY,
                    uid TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    bot_id TEXT NOT NULL,
                    bot_self_id TEXT NOT NULL,
                    ws_bot_id TEXT NOT NULL,
                    user_type TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    created_at REAL NOT NULL,
                    fail_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(gacha_upload_tokens)").fetchall()
            }
            if "fail_count" not in cols:
                conn.execute(
                    "ALTER TABLE gacha_upload_tokens ADD COLUMN fail_count INTEGER NOT NULL DEFAULT 0"
                )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_gacha_upload_user
                ON gacha_upload_tokens (user_id, bot_id)
                """
            )

    def _prune_locked(self, conn: sqlite3.Connection, now: float) -> None:
        conn.execute("DELETE FROM gacha_upload_tokens WHERE expires_at <= ?", (now,))
        cur = conn.execute("SELECT COUNT(*) FROM gacha_upload_tokens")
        total = int(cur.fetchone()[0])
        if total > MAX_ACTIVE_TOKENS:
            excess = total - MAX_ACTIVE_TOKENS
            conn.execute(
                """
                DELETE FROM gacha_upload_tokens
                WHERE token IN (
                    SELECT token FROM gacha_upload_tokens
                    ORDER BY created_at ASC
                    LIMIT ?
                )
                """,
                (excess,),
            )

    def issue(
        self,
        *,
        uid: str,
        user_id: str,
        bot_id: str,
        bot_self_id: str,
        ws_bot_id: str,
        user_type: str,
        group_id: str,
        ttl_seconds: int,
    ) -> UploadTokenSession:
        now = time.time()
        expires_at = now + max(60, ttl_seconds)
        # 纯十六进制 32 位凭证（128-bit 熵），不含 '-' / '_'，彻底避免聊天客户端解析截断
        token = secrets.token_hex(16)

        with self._connect() as conn:
            self._prune_locked(conn, now)
            # 同用户重新申请时立即撤销旧 Token，避免旧命令误传
            conn.execute(
                "DELETE FROM gacha_upload_tokens WHERE user_id = ? AND bot_id = ?",
                (user_id, bot_id),
            )
            conn.execute(
                """
                INSERT INTO gacha_upload_tokens
                    (token, uid, user_id, bot_id, bot_self_id, ws_bot_id, user_type, group_id, expires_at, created_at, fail_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    token,
                    uid,
                    user_id,
                    bot_id,
                    bot_self_id,
                    ws_bot_id,
                    user_type,
                    group_id,
                    expires_at,
                    now,
                ),
            )

        return UploadTokenSession(
            token=token,
            uid=uid,
            user_id=user_id,
            bot_id=bot_id,
            bot_self_id=bot_self_id,
            ws_bot_id=ws_bot_id,
            user_type=user_type,
            group_id=group_id,
            expires_at=expires_at,
        )

    def get(self, token: str) -> UploadTokenSession | None:
        if not token or len(token) > 128:
            return None
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM gacha_upload_tokens WHERE token = ?",
                (token,),
            ).fetchone()
            if row is None:
                return None
            if float(row["expires_at"]) <= now:
                conn.execute(
                    "DELETE FROM gacha_upload_tokens WHERE token = ?",
                    (token,),
                )
                return None
            return UploadTokenSession(
                token=str(row["token"]),
                uid=str(row["uid"]),
                user_id=str(row["user_id"]),
                bot_id=str(row["bot_id"]),
                bot_self_id=str(row["bot_self_id"]),
                ws_bot_id=str(row["ws_bot_id"]),
                user_type=str(row["user_type"]),
                group_id=str(row["group_id"]),
                expires_at=float(row["expires_at"]),
            )

    def record_failure(self, token: str) -> bool:
        """递增单 Token 失败计数；达到上限时自动销毁 Token 并返回 True。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT fail_count FROM gacha_upload_tokens WHERE token = ?",
                (token,),
            ).fetchone()
            if row is None:
                return True
            next_count = int(row["fail_count"]) + 1
            if next_count >= MAX_TOKEN_FAILURES:
                conn.execute(
                    "DELETE FROM gacha_upload_tokens WHERE token = ?",
                    (token,),
                )
                return True
            conn.execute(
                "UPDATE gacha_upload_tokens SET fail_count = ? WHERE token = ?",
                (next_count, token),
            )
            return False

    def consume(self, token: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM gacha_upload_tokens WHERE token = ?",
                (token,),
            )
            return cur.rowcount > 0


TOKEN_STORE = UploadTokenStore()


async def issue_upload_session_for_event(ev: Event, uid: str) -> UploadTokenSession:
    ttl = get_upload_ttl_seconds()
    ws_bot_id = str(ev.WS_BOT_ID or ev.bot_id)
    user_type = str(ev.user_type or ("group" if ev.group_id else "direct"))
    return await asyncio.to_thread(
        TOKEN_STORE.issue,
        uid=uid,
        user_id=str(ev.user_id),
        bot_id=str(ev.bot_id),
        bot_self_id=str(ev.bot_self_id or ""),
        ws_bot_id=ws_bot_id,
        user_type=user_type,
        group_id=str(ev.group_id or ""),
        ttl_seconds=ttl,
    )


def build_powershell_oneliner(server_url: str, token: str, uid: str) -> str:
    # 故意避免使用 $ / ' / _ / ; 等符号，防止 QQ/Markdown/LaTeX 客户端将其误解析为公式导致命令损坏
    _ = uid
    run_url = f"{server_url}{RUN_ROUTE_PREFIX}/{token}"
    return f"irm {run_url} | iex"


def _resolve_target_type(
    user_type: str,
    group_id: str,
) -> Literal["group", "direct", "channel", "sub_channel"]:
    if user_type == "group":
        return "group"
    if user_type == "direct":
        return "direct"
    if user_type == "channel":
        return "channel"
    if user_type == "sub_channel":
        return "sub_channel"
    return "group" if group_id else "direct"


async def _notify_upload_success(
    session: UploadTokenSession,
    summary: ImportSummary,
) -> None:
    bot = gss.active_bot.get(session.ws_bot_id) or gss.active_bot.get(session.bot_id)
    if bot is None:
        logger.debug("[SilverUID·抽卡] 未找到原会话 Bot 连接，跳过主动回推")
        return

    target_type = _resolve_target_type(session.user_type, session.group_id)
    target_id = session.group_id if target_type == "group" and session.group_id else session.user_id

    try:
        await bot.target_send(
            f"[白银之城] {summary.format_message()}",
            target_type,
            target_id,
            session.bot_id,
            session.bot_self_id,
            at_sender=(target_type == "group"),
            sender_id=session.user_id,
            group_id=session.group_id or None,
        )
    except Exception as exc:
        logger.warning(f"[SilverUID·抽卡] 主动回推文字摘要失败: {exc}")
        return

    if not bool(SilverConfig.get_config("SilverGachaAutoSendCard").data):
        return

    if summary.total_records <= 0:
        return

    try:
        from .draw_gachalogs import draw_gacha_card

        img_bytes = await draw_gacha_card(summary.stored)
        await bot.target_send(
            img_bytes,
            target_type,
            target_id,
            session.bot_id,
            session.bot_self_id,
            sender_id=session.user_id,
            group_id=session.group_id or None,
        )
    except Exception as exc:
        logger.warning(f"[SilverUID·抽卡] 主动回推抽卡记录图失败: {exc}")


def _write_and_import_tmp(
    tmp_path: Path,
    raw_body: bytes,
    expected_uid: str,
) -> ImportSummary:
    tmp_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        tmp_path.write_bytes(raw_body)
        payload = parse_gacha_import_bytes(tmp_path.read_bytes())
        if not payload.role_id:
            raise ValueError("上传数据缺少 role_id（游戏 UID），已拒绝导入")
        return import_gacha_payload(
            expected_uid,
            payload,
            require_uid_match=True,
        )
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def _escape_ps_single_quoted(val: str) -> str:
    return val.replace("'", "''")


async def handle_script_download() -> Response:
    if not SCRIPT_ASSET_PATH.is_file():
        return PlainTextResponse(
            "SilverUID capture script asset not found.",
            status_code=404,
            media_type="text/plain; charset=utf-8",
        )
    text = await asyncio.to_thread(SCRIPT_ASSET_PATH.read_text, encoding="utf-8-sig")
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\n", "\r\n")
    return PlainTextResponse(
        text,
        status_code=200,
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


async def handle_run_script(
    token: str,
    request: Request,
    *,
    token_store: UploadTokenStore = TOKEN_STORE,
    rate_limiter: _BoundedIPRateLimiter = _UPLOAD_RATE_LIMITER,
) -> Response:
    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.allow(client_ip):
        return PlainTextResponse(
            "Write-Host '[错误] 请求过于频繁，请稍后再试。' -ForegroundColor Red\r\n",
            status_code=200,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    session = await asyncio.to_thread(token_store.get, token)
    if session is None:
        return PlainTextResponse(
            "Write-Host '[错误] 上传凭证无效或已过期，请重新向 Bot 发送「by抽卡帮助」获取新命令。' -ForegroundColor Red\r\n",
            status_code=200,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    if not SCRIPT_ASSET_PATH.is_file():
        return PlainTextResponse(
            "Write-Host '[错误] 服务端脚本文件缺失。' -ForegroundColor Red\r\n",
            status_code=200,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    server_url = resolve_server_url() or str(request.base_url).rstrip("/")
    upload_url = f"{server_url}{UPLOAD_ROUTE_PREFIX}/{session.token}"

    text = await asyncio.to_thread(SCRIPT_ASSET_PATH.read_text, encoding="utf-8-sig")
    text = text.lstrip("\ufeff")
    text = text.replace("__SILVER_UPLOAD_URL__", _escape_ps_single_quoted(upload_url))
    text = text.replace("__SILVER_EXPECTED_UID__", _escape_ps_single_quoted(session.uid))
    text = text.replace("\r\n", "\n").replace("\n", "\r\n")

    return PlainTextResponse(
        text,
        status_code=200,
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


async def handle_gacha_upload(
    token: str,
    request: Request,
    *,
    token_store: UploadTokenStore = TOKEN_STORE,
    tmp_dir: Path = GACHA_UPLOAD_TMP_PATH,
    notify: bool = True,
    rate_limiter: _BoundedIPRateLimiter = _UPLOAD_RATE_LIMITER,
) -> JSONResponse:
    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.allow(client_ip):
        return JSONResponse(
            {"ok": False, "message": "请求过于频繁，请稍后再试"},
            status_code=429,
        )

    session = await asyncio.to_thread(token_store.get, token)
    if session is None:
        return JSONResponse(
            {"ok": False, "message": "上传凭证无效或已过期，请重新向 Bot 发送「by抽卡帮助」获取新命令"},
            status_code=404,
        )

    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_UPLOAD_BYTES:
                return JSONResponse(
                    {"ok": False, "message": "上传数据超过 5MB 上限"},
                    status_code=413,
                )
        except ValueError:
            pass

    raw_body = await request.body()
    if not raw_body:
        await asyncio.to_thread(token_store.record_failure, token)
        return JSONResponse(
            {"ok": False, "message": "上传内容为空"},
            status_code=400,
        )
    if len(raw_body) > MAX_UPLOAD_BYTES:
        return JSONResponse(
            {"ok": False, "message": "上传数据超过 5MB 上限"},
            status_code=413,
        )

    safe_name = "".join(c for c in token if c.isalnum() or c in ("-", "_"))[:48] or "upload"
    tmp_path = tmp_dir / f"{safe_name}_{int(time.time() * 1000)}.json"

    try:
        summary = await asyncio.to_thread(
            _write_and_import_tmp,
            tmp_path,
            raw_body,
            session.uid,
        )
    except ValueError as exc:
        revoked = await asyncio.to_thread(token_store.record_failure, token)
        suffix = "（错误次数过多，本次凭证已自动作废，请重新获取）" if revoked else ""
        return JSONResponse(
            {"ok": False, "message": f"{exc}{suffix}"},
            status_code=400,
        )
    except Exception as exc:
        logger.exception(f"[SilverUID·抽卡] 自动上传解析入库失败: {exc}")
        return JSONResponse(
            {"ok": False, "message": "服务端处理抽卡记录失败，请稍后重试或改用本地 JSON 文件导入"},
            status_code=500,
        )

    await asyncio.to_thread(token_store.consume, token)

    if notify:
        create_background_task(_notify_upload_success(session, summary))

    return JSONResponse(
        {
            "ok": True,
            "uid": summary.uid,
            "added": summary.total_added,
            "total": summary.total_records,
            "message": f"UID {summary.uid} 导入成功：本次新增 {summary.total_added} 抽，累计 {summary.total_records} 抽",
        },
        status_code=200,
    )


async def _gacha_run_endpoint(token: str, request: Request) -> Response:
    return await handle_run_script(token, request)


async def _gacha_upload_endpoint(token: str, request: Request) -> JSONResponse:
    return await handle_gacha_upload(token, request)


def register_gacha_routes() -> None:
    existing_paths = {
        route.path for route in app.routes if isinstance(route, APIRoute)
    }
    if SCRIPT_ROUTE_PATH not in existing_paths:
        app.add_api_route(
            SCRIPT_ROUTE_PATH,
            handle_script_download,
            methods=["GET"],
            include_in_schema=False,
        )
    run_path = f"{RUN_ROUTE_PREFIX}/{{token}}"
    if run_path not in existing_paths:
        app.add_api_route(
            run_path,
            _gacha_run_endpoint,
            methods=["GET"],
            include_in_schema=False,
        )
    upload_path = f"{UPLOAD_ROUTE_PREFIX}/{{token}}"
    if upload_path not in existing_paths:
        app.add_api_route(
            upload_path,
            _gacha_upload_endpoint,
            methods=["POST"],
            include_in_schema=False,
        )


register_gacha_routes()
