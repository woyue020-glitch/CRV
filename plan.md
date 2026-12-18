# 分区计划：section（主题）+ content（内容属性）

状态：已实现（2026-12-18，桌面端已在真实浏览器验证）
日期：2026-12-18
项目：directus-deploy（https://woyue.new.tg:8443/gallery/）

## 目标

- 主题分区（旅游、学习、……）与内容属性（正常 / 非正常）分开，互不干扰。
- gallery 顶部按主题切换；内容属性用独立筛选控件。
- 不扩大现有权限边界（viewer 令牌仍不能写 `items` / `sections`）。
- 访问隔离（正常区公开、非正常区加锁）不在本期范围，见文末。

## 数据模型

### 新集合 `sections`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | integer, PK | 自增 |
| `name` | string | 显示名，如「旅游」 |
| `slug` | string | URL 用，如 `travel`；前端 `?section=travel` |
| `sort` | integer | tab 排序 |

初始只建一行：`成人 / adult / 0`。旅游、学习等以后按需添加。

### `items` 新字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `section` | M2O → `sections` | 主题分区 |
| `content` | string 枚举 | `normal` / `sensitive`，Directus 里显示为「正常 / 非正常」 |

- 现有 6 条视频迁移为：`section = 成人`，`content = sensitive`。
- 一条视频只属于一个分区；交叉主题继续用 `tags`。

## 权限（viewer 策略）

- 新增一条：`sections` **read**（flat 规则，`fields: ["*"]`，不触发付费门槛）。
- 不给 `items` 写权限、不给 `sections` 写权限。
- 理由：Caddy 对任何访问者都注入 viewer 令牌，一旦开放 `items` 更新，等于任何人都能改标题、文件等所有字段。所以分区归类只在 Directus 后台做。

## 前端（site/）

- `state.section`（slug 或 null）、`state.content`（`all` / `normal` / `sensitive`）。
- 顶部 tab：全部 / 成人 / 旅游 / 学习……，带数量；空分区隐藏。
- 内容属性控件：小的分段按钮或下拉（全部 / 正常 / 非正常）。
- `matches()` 顺序：分区 → 内容属性 → 标签 → 搜索。
- URL 同步：`?section=travel&content=normal`，与 `?item=<id>` 深链兼容；打开深链时若条目被当前筛选隐藏，自动放宽筛选把它显示出来。
- 详情页：显示分区名和内容属性（只读）。
- 卡片：在「全部」视图下显示分区角标；内容属性只在详情和筛选控件里出现，避免视觉噪音。
- 标签编辑器（详情页）不变。
- 缓存版本号升到 `v=8`。

### UI 布局（草案）

```
┌────────────────────────────────────────────────────────────┐
│ Media Library                                 [ 搜索… ]    │
├────────────────────────────────────────────────────────────┤
│ ( 全部 6 ) ( 成人 6 ) ( 旅游 ) ( 学习 )   ← 分区 tab，横排  │
│                                                            │
│ 内容 [全部] [正常] [非正常]     标签 [全部] [日本] [美食] … │
├────────────────────────────────────────────────────────────┤
│  ┌────────────┐  ┌────────────┐  ┌────────────┐            │
│  │成人       │  │            │  │            │ ← 分区角标  │
│  │   缩略图    │  │            │  │            │            │
│  │       0:13 │  │            │  │            │ ← 时长      │
│  ├────────────┤  ├────────────┤  ├────────────┤            │
│  │ 标题        │  │            │  │            │            │
│  │ ★8 · 标签   │  │            │  │            │            │
│  └────────────┘  └────────────┘  └────────────┘            │
└────────────────────────────────────────────────────────────┘
```

交互规则：

- 分区 tab 单选，再点一次当前分区回到「全部」；数量为 0 的分区隐藏；tab 数量 = 当前内容属性筛选后的条数。
- 内容属性为分段按钮（全部 / 正常 / 非正常），默认「全部」。
- URL 同步 `?section=travel&content=normal`（`replaceState`，不刷历史）；`?item=<id>` 深链仍可打开，被筛选隐藏时自动放宽。
- 卡片分区角标只在「全部」视图显示；「非正常」角标只在内容筛选为「全部」时出现在缩略图右上角。
- 详情弹层 meta 多两行：分区、内容（只读）。
- 手机端：分区 tab 与标签行横向滚动，网格保持两列。
- 不变：搜索、网格、懒加载缩略图、LQIP、详情翻页、标签编辑器。

## Directus 后台配置

1. 新建 `sections` 集合与字段（管理界面或 API 脚本）。
2. `items.section`：interface `select-dropdown-m2o`，display 用 `{{name}}`。
3. `items.content`：interface `select-dropdown`，choices：正常=`normal`、非正常=`sensitive`。
4. 在「Settings → Access Policies → viewer」确认 `sections` read。
5. 迁移现有 6 条：`section=成人`、`content=sensitive`。

## Flow（上传自动建档）

现有 Flow「Auto-create item from uploaded file」的 payload 增加：

```
section: <成人的 id>
content: "sensitive"
```

`content` 默认 `sensitive` 是 fail-safe：以后真要做隔离时，未审核的新视频不会自动进公开区；正常的视频手动改成 `normal` 即可。

注意：Flow 的 payload 里写死的是分区 id（当前 `成人` 的 id 为 `1`）。如果在 Directus 里删掉并重建该分区，id 会变，需要同步更新 Flow。

## 迁移步骤

1. 服务器上先跑 `bash backup.sh`。
2. 建 `sections` 集合并插入「成人」。
3. 加 `items.section`、`items.content` 字段。
4. 批量 PATCH 现有 6 条。
5. 加 viewer 的 `sections` read 权限。
6. 更新 Flow payload。
7. 推送前端改动（git push vps master → updateInstead 自动更新工作区）。

## 验证清单

- [x] gallery 显示「全部 / 成人」，成人下全部条目（36 条）。
- [x] `?section=adult` 深链生效；`?item=<id>` 仍能直接打开。
- [x] 内容属性筛选切换正常。
- [x] 详情页打标签 / 摘标签仍然工作。
- [x] viewer 不能建分区、不能改条目（403）。
- [ ] 手机宽度下 tab 可横向滚动，布局不破（未单独验证）。
- [x] `bash status.sh` 健康，`https://woyue.new.tg:8443/api/server/health` 返回 ok。

## 以后怎么用

日常流程：

1. **上传**：Directus → File Library 上传视频，Flow 自动在 `items` 建一条记录（成人 / 非正常）。
2. **归类**：Directus → Content → `items` → 打开条目，`section` 选「旅游」，`content` 选「正常」。可多选后批量修改。
3. **浏览**：gallery 顶部 tab 点「旅游」，或在「全部」里看。
4. **加新分区**：Directus → `sections` → 新建一行（`name=学习`、`slug=study`、`sort=2`），gallery 自动出现该 tab，无需改代码。
5. **调整顺序 / 改名**：直接改 `sections` 行。
6. **打标签**：gallery 详情页里加 / 删（现有的标签编辑器）。
7. **备份**：服务器 cron 每天 03:00 自动备份；大改结构前手动 `bash backup.sh`。

## 不做的事（以后可选）

- **访问隔离**：纯前端 tab 不构成隔离，同一令牌能读全库，文件也能按 id 直取。真要「正常区公开、非正常区加锁」，可选 Caddy `basic_auth`（整站或子路径）、拆集合分别授权、公开区静态导出，或购买 Directus 授权版使用字段过滤权限。
- **一条视频多个分区**（M2M）：目前用 M2O + 标签覆盖交叉主题。
- **gallery 内改分区**：需要 `items` 更新权限，在共享令牌架构下不安全，故不做。
