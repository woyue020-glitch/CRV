# CRV

手机视频拉取、合并与整理的记录与方法论。

## 文档

| 文件 | 内容 |
|---|---|
| `方法论-手机视频拉取到整理.md` | 完整方法论：从手机拉取 → 校验 → 合并 → 去重整理，含踩过的坑与对策 |
| `合并记录.md` | 本次实操的结果记录（36,161 个文件 / 53 GB / 275 个目录 → 537 个成品） |

## 脚本

| 文件 | 用途 |
|---|---|
| `pull-phone.ps1` | 手机 → 本地批量拉取（断点续传） |
| `scripts/hls_merge_all.py` | HLS 分片 → MP4 批量合并 |
| `scripts/pull_missing_files.py` | 按清单补拉缺失文件 |
| `scripts/verify_copy.py` | 本地副本与手机三级校验 |
| `scripts/media_inventory_probe_dedupe.py` | 媒体体检 + 精确去重分析 |
| `scripts/organize_and_dedupe.py` | 分桶整理（成品/未完成/重复） |
| `scripts/cleanup_merged_sources.py` | 已合并源文件清理 |
| `scripts/repair_broken_mp4.py` | 损坏 MP4 修复尝试 |

## 目录

| 位置 | 内容 |
|---|---|
| `merged\` | 成品 MP4 库（537 个） |
| `_未完成\` | 不完整目录与损坏文件（待以后处理） |
| `片\_重复\` | 重复文件（确认后可删） |
| `_记录\` | 运行日志与汇总数据 |

> 媒体文件已被 `.gitignore` 排除，不会进入版本库。
