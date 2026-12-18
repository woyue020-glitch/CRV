# 手机连接 ADB 说明

> 本机 adb 路径: `C:\Users\Admin1\AppData\Local\Android\Sdk\platform-tools\adb.exe`
> 本项目手机序列号: `10AE8P1EJN0028U`（`adb devices` 里显示的编号）

## 一、USB 连接（最常用）

### 1. 手机端准备（只需一次）

1. 设置 → 关于手机 → 连点「版本号」7 次，开启开发者模式
2. 设置 → 开发者选项 → 打开「USB 调试」
3. 小米/荣耀等品牌还需打开「USB 安装」或关闭「仅充电时限制调试」

### 2. 连接

1. 数据线连接电脑（要能传输数据的线，纯充电线不行）
2. 手机弹出「允许 USB 调试吗？」→ 勾选「始终允许」→ 确定
   - 如果没弹窗：拔插一次，或在开发者选项里点「撤销 USB 调试授权」再插

### 3. 电脑端验证

```powershell
adb devices
# 期望输出:
# List of devices attached
# 10AE8P1EJN0028U    device

adb -s 10AE8P1EJN0028U get-state    # 输出 device
```

状态含义：

| 状态 | 含义 | 处理 |
|---|---|---|
| `device` | 正常 | 可以直接用 |
| `unauthorized` | 手机还没授权 | 看手机弹窗，勾选始终允许 |
| `offline` | 连接异常 | `adb kill-server` 后重新 `adb devices` |
| 列表为空 | 没识别到 | 换线/换口，检查驱动和 USB 调试开关 |

## 二、无线连接（Android 11+，可选）

1. 手机和电脑连同一个 WiFi
2. 手机: 开发者选项 → 「无线调试」→ 打开 → 点「使用配对码配对设备」
3. 电脑:

```powershell
adb pair <手机IP>:<配对端口>     # 输入手机显示的 6 位配对码
adb connect <手机IP>:<调试端口>  # 端口在「无线调试」主页面显示
adb devices                     # 应出现 <手机IP>:<端口>  device
```

注意：无线调试的 IP 每次重连可能变化，用前重新确认。

## 三、常用命令

```powershell
adb devices                       # 列出设备
adb kill-server; adb start-server  # 重启 adb 服务
adb -s <serial> shell ls /sdcard/Download   # 在手机上执行命令
adb -s <serial> pull <手机路径> <电脑路径>    # 拉取
adb -s <serial> exec-out find <目录> -type f  # 流式输出(适合枚举清单)
```

Windows 上 `adb pull` 的两个已知坑（整目录漏建子目录、文件拉到已存在目录路径拼接错误）及绕法见 `方法论-手机视频拉取到整理.md`。

## 四、连上之后

拉取可用本仓库的 `pull-phone.ps1`（带断点续传）：

```powershell
powershell -ExecutionPolicy Bypass -File D:\PARK\CRVedio\pull-phone.ps1
```

脚本头部变量（`$adb` / `$serial` / `$remote` / `$local`）按需修改。
