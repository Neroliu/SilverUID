# SilverUID

《白银之城》（Silver Palace）的 [GsCore](https://github.com/Genshin-bots/gsuid_core) 插件。

已实现 **UID 绑定管理、Windows PowerShell 一键抓包自动上传与破幕抽卡统计图、官网角色名称与头像每日同步、多提供方角色攻略图、官方公告查询与群订阅、国服标准角色别名与资源仓自动同步**。

## 默认指令前缀

`by` / `BY` / `sp` / `SP`（可在 GsCore 控制台调整）

## 功能一览

### UID 绑定与破幕（抽卡）记录
- `by绑定 <UID>`：绑定游戏 UID（支持国服/国际服多 UID 管理，使用抽卡功能前置）
- `by查看` / `by查看uid`：查看已绑定的全部 UID 与已存抽卡总数
- `by切换 [UID]`：切换当前活跃 UID（不传参数时自动轮换下一个）
- `by解绑 [UID]`：解绑指定 UID
- `by抽卡帮助`：签发一次性上传凭证并返回 Windows PowerShell 一键抓包自动上传命令（零 Python / OpenSSL 依赖，退出自动还原代理并清理临时证书）
- `by抽卡记录 [卡池名]` / `by破幕记录`：生成并发送破幕抽卡统计卡片（含官网角色头像、平均出金、UP 占比、保底进度条、单池筛选）
- `by导入抽卡`：支持一键自动回传，也支持直接将 `silver_gacha_<UID>.json`（或单池 `pool_*.json`）发到**私聊或群聊**自动兜底导入
- `by导出抽卡记录`：导出当前绑定 UID 的标准 JSON 备份文件
- `by删除抽卡记录 确认`：自动备份后删除当前 UID 本地抽卡记录

### 角色与动机（武器）图鉴
- `by<角色名>图鉴` / `by<角色名>wiki` / `by<角色名>介绍`：查看角色总览图鉴（高清半身卡 + 属性 + 技能速览 + 人格速览，支持别名）
- `by<角色名>技能` / `by<角色名>天赋` / `by<角色名>jn`：查看角色完整技能机制说明
- `by<角色名>命座` / `by<角色名>人格` / `by<角色名>共鸣链`：查看角色 6 阶人格（命座）完整详情
- `by<动机名>图鉴` / `by<动机名>介绍` / `by<动机名>动机`：查看动机（武器）雕花图标、属性、精炼特效与故事（支持不带「之谜」简写）
- `by角色列表` / `by动机列表` / `by武器列表`：查看全角色或全动机高清图鉴网格墙

### 官方公告与订阅
- `by公告`：查询《白银之城》官网（`www.silverpalace.cn`）最新「资讯 / 活动 / 公告」三栏汇总图
- `by公告 <ID>`：查看指定编号的官方公告完整图文详情与官网原文二维码（例：`by公告 53`）
- `by订阅公告` / `by取消订阅公告`（群管理）：本群开启或取消官方新公告自动推送

### 角色与专题攻略
- `by<角色名>攻略` / `by<角色名>gl`：查询指定角色攻略图（支持国服标准名及繁中/英文/外号别名，如 `by厄什栗攻略`、`by灰姑娘攻略`、`by侦探gl`）
- `by强度榜` / `by节奏榜` / `by开荒攻略` / `by配队榜`：查询通用专题攻略图
- `by攻略提供方` / `by攻略列表`：查看当前已启用的攻略提供方与收录数量

### 角色别名、分群过滤与资源同步
- `by<角色名>别名` / `by添加角色<角色名>别名<新别名>` / `by删除角色<角色名>别名<别名>`
- `by设置排除攻略 <提供方1> <提供方2>`（群管理）
- `by下载全部资源` / `by强制下载全部资源`（管理员）：同步 `SilverMeta` 资源仓并检查官网角色/头像更新
- `by帮助`：查看插件帮助图

## 后台域名配置（开启抽卡一键自动上传）

参考 `XutheringWavesUID` 的登录域名配置习惯，管理员可在 GsCore WebConsole **配置管理 → SilverUID配置** 中配置：

- `SilverServerUrl`（抽卡服务域名）：填写反代/穿透后的公网域名或地址（如 `bot.example.com` 或 `https://bot.example.com:8765`，未写协议自动补 `https://`）。
- `SilverUseCoreHostFallback`：未填域名时是否回退 `core_config` 的 `HOST:PORT`（默认关闭，仅适合本机/局域网自用；插件绝不自动探测公网 IP）。
- `SilverGachaUploadTTL`：一次性上传 Token 有效秒数（默认 `600` 秒）。
- `SilverGachaAutoSendCard`：导入完成后是否主动推送最新抽卡记录图（默认开启）。
- `SilverGachaHideUid`：抽卡记录图 UID 脱敏开关（默认关闭）。
- `SilverOfficialCharsAutoSync`：是否每日定时检查白银之城官网角色名称与头像更新（默认开启）。

服务端自动复用 GsCore 原生 Web 服务，无需额外开放端口：
- `GET /api/silveruid/gacha/script.ps1`：下发纯 PowerShell 一键抓包上传脚本
- `POST /api/silveruid/gacha/upload/{token}`：接收上传 JSON → 临时落盘于 `data/SilverUID/tmp/gacha_upload/` → 校验并合并入库 → 立即删除临时文件并主动回推结果

## 攻略资源仓与数据路径

- GitHub 资源仓：<https://github.com/Neroliu/SilverMeta>（支持 CNB 镜像优先 + GitHub 回退，每日定时同步官网角色、开源社区 [mc-ctrl/SilverPalaceWiki](https://github.com/mc-ctrl/SilverPalaceWiki)（GPL-3.0）图鉴数据/角色方头/动机图标以及攻略图）
- 所有运行时数据严格保存在 `data/SilverUID/`，不写入插件源码目录：
  - `data/SilverUID/players/{uid}/gacha_logs.json`：玩家抽卡记录
  - `data/SilverUID/backup/gacha_backup/{uid}/`：自动备份（最多保留 10 份）
  - `data/SilverUID/tmp/gacha_upload/`：上传临时目录（解析完成后立即清理）
  - `data/SilverUID/cache/official_chars/`：官网角色与头像增量缓存
  - `data/SilverUID/meta/`：远端 `SilverMeta` 仓库本地副本

## 隐私与安全说明

- 本插件不收集、不上报任何用户聊天记录或抽卡数据至第三方服务器，全部抽卡历史严格保存在部署者本机 `data/SilverUID/` 目录。
- Windows 一键抓取脚本仅在抓包期间对白银之城两个官方抽卡域名做本机临时解密，其余网络流量原样透传；脚本结束时会自动还原系统代理并卸载临时自签证书。
- 一键直传凭证绑定目标 UID 校验（仅接受对应 `role_id` 数据）、一次性有效、超时自动过期，并内置单凭证失败熔断与 IP 频控保护。
