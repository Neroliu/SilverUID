# SilverUID

《白银之城》（Silver Palace）的 [GsCore](https://github.com/Genshin-bots/gsuid_core) 插件。

当前《白银之城》尚未推出类似库街区 / 塔吉多的官方社区接口，插件优先接入**多提供方角色攻略图、专题榜单、国服标准角色别名与资源仓自动同步**，并为后续官方接口/抽卡记录接入预留清晰分层结构。

## 默认指令前缀

`by` / `BY` / `sp` / `SP`（可在 GsCore 控制台调整）

## 功能一览

### 官方公告与订阅
- `by公告`：查询《白银之城》官网（`www.silverpalace.cn`）最新「资讯 / 活动 / 公告」三栏汇总图
- `by公告 <ID>`：查看指定编号的官方公告完整图文详情与官网原文二维码（例：`by公告 53`）
- `by订阅公告` / `by取消订阅公告`（群管理）：本群开启或取消官方新公告自动推送（支持配置 `SilverAnnOpen` 与 `SilverAnnCheckMinutes`）

### 角色与专题攻略
- `by<角色名>攻略` / `by<角色名>gl`：查询指定角色攻略图（支持国服标准名及繁中/英文/外号别名，如 `by厄什栗攻略`、`by灰姑娘攻略`、`by侦探gl`；输入有误时自动给出模糊匹配建议）
- `by强度榜` / `by节奏榜` / `by开荒攻略` / `by配队榜`：查询通用专题攻略图
- `by攻略提供方` / `by攻略列表`：查看当前已启用的攻略提供方与收录数量

### 角色别名管理
- `by<角色名>别名` / `by<角色名>别名列表`：查看角色所有预置与自定义别名
- `by添加角色<角色名>别名<新别名>`（管理员）：新增用户态自定义别名
- `by删除角色<角色名>别名<别名>`（管理员）：删除用户态自定义别名

### 分群过滤与资源同步
- `by设置排除攻略 <提供方1> <提供方2>`（群管理）：本群屏蔽指定攻略提供方；不带参数或输入 `清空` 可重置
- `by下载全部资源` / `by强制下载全部资源`（管理员）：手动从 `SilverMeta` 资源仓拉取最新角色元数据与攻略图
- `by帮助`：查看插件帮助图

## 攻略资源仓与 CNB 镜像

- GitHub 资源仓：<https://github.com/Neroliu/SilverMeta>
- 默认提供方映射：
  - `叫我棉被` → `guide/JMWB/`
  - `梦轩dada` → `guide/MengXuan/`
- 所有运行时配置、同步资源与自定义攻略均保存在 `data/SilverUID/`，不写入插件源码目录：
  - `data/SilverUID/meta/`：远端 `SilverMeta` 仓库本地副本
  - `data/SilverUID/custom/guide/<提供方>/`：本地自定义攻略目录（支持覆盖或补充远端图片）
  - `data/SilverUID/alias/char_alias.json`：用户态角色别名
  - `data/SilverUID/guide_config.json`：分群排除攻略配置

在 GsCore Web 控制台配置 `SilverResourceCNBUrl` 后，插件会优先通过 CNB 镜像拉取并在失败时自动回退至 GitHub。
