# Steam 创意工坊本地打包下载 (Microsoft Edge 插件)

在 Steam 创意工坊条目页（`steamcommunity.com/sharedfiles/filedetails/?id=...`）提供一个紧凑操作条：点击按钮后，自动定位本地已下载的 Steam 创意工坊文件，将其打包为 **ZIP** 或 **7Z** 压缩包，并调用 Edge 的 `chrome.downloads.download` 接口直接保存到你的浏览器下载目录。

支持 **Windows 64 位** 与 **Linux** 的 Microsoft Edge。

## 目录结构

```text
.
├── extension/                    # Edge Manifest V3 扩展目录（已固定 ID）
│   ├── manifest.json
│   ├── background.js             # Service Worker（Native Messaging + downloads.download）
│   ├── content.js / content.css  # 注入 Steam 创意工坊条目页的紧凑按钮与状态栏
│   ├── popup.html / popup.js / popup.css  # 弹窗设置（格式、0–9 压缩强度旋钮等，自动保存）
│   └── icons/                    # 扩展图标 (16/48/128)
└── native-host/                  # 跨平台本地 Native Messaging 助手
    ├── steam_workshop_packer.py  # 核心打包与本地发现服务（支持 Windows / Linux）
    ├── steam_workshop_packer.bat # Windows 64 位启动器
    ├── install_win64.bat         # Windows 64 位双击一键注册脚本（免输 ID）
    ├── uninstall_win64.bat       # Windows 64 位卸载脚本
    ├── build_win64_exe.bat       # 可选：在 Windows 上打包独立 64 位 .exe（免 Python）
    ├── install_linux.sh          # Linux 一键注册脚本（免输 ID）
    ├── uninstall_linux.sh        # Linux 卸载脚本
    └── test_packer.py            # 单元测试与端到端测试
```

---

## 安装步骤

### 第一步：在 Edge 中加载扩展（Windows / Linux 通用）
1. 打开 Edge 浏览器，地址栏输入 `edge://extensions` 并回车。
2. 开启右上角的 **开发人员模式**。
3. 点击 **加载解压缩的扩展**，选择本项目的 `extension/` 目录（扩展已内置固定公钥，ID 恒为 `dcacdikhdhdgjpbgpfikeecinkmkcebb`）。

### 第二步：注册本地 Native Messaging 助手

#### Windows 64 位
1. 确保本机已安装 Python 3（或先运行 `native-host\build_win64_exe.bat` 生成独立 `steam_workshop_packer.exe`）。
2. 直接双击运行：
   ```text
   native-host\install_win64.bat
   ```
   脚本会自动将配置写入 `%LOCALAPPDATA%\SteamWorkshopPacker\com.steam.workshop_packer.json` 并注册到当前用户 Edge 注册表（`HKCU\Software\Microsoft\Edge\NativeMessagingHosts\com.steam.workshop_packer`），无需管理员权限，也无需手动填写扩展 ID。

> **关于 Windows 7Z 支持**：
> - **ZIP** 格式开箱即用。
> - **7Z** 格式会自动识别 `C:\Program Files\7-Zip\7z.exe`（64 位 7-Zip）、系统 `PATH` 中的 `7z` 或 Python `py7zr` 模块。如需导出 `.7z`，安装官方 [7-Zip](https://www.7-zip.org/) 或执行 `winget install 7zip.7zip` 即可。

#### Linux
在项目根目录直接运行安装脚本（无需任何参数）：

```bash
./native-host/install_linux.sh
```

> **关于 Linux 7Z 支持**：
> - **ZIP** 格式开箱即用。
> - **7Z** 格式支持系统 `7z` / `7zz` / `7za`（如 `sudo apt install 7zip` / `sudo pacman -S 7zip`）或 `pip install py7zr`。

---

## 使用方法

1. 确保你已在 Steam 客户端中订阅了对应创意工坊条目且本地已下载完成。
2. 在 Edge 中打开该条目的 Steam 创意工坊网页，订阅区下方会出现紧凑的 **打包下载本地文件** 工具条。
3. 点击右上角扩展图标，可在弹窗中切换 **ZIP / 7Z** 格式、通过旋钮调节 **0–9 档压缩强度**、设置“另存为”或额外 Steam 库路径（所有设置自动保存）。
4. 点击工坊页面的 **打包下载本地文件** 按钮，压缩包会自动通过 Edge 下载到默认下载目录。

## 卸载本地助手

- **Windows 64 位**：双击 `native-host\uninstall_win64.bat`
- **Linux**：运行 `./native-host/uninstall_linux.sh`
- 最后在 `edge://extensions` 中移除扩展即可。

## 运行测试

```bash
python3 -m unittest discover -s native-host -p "test_*.py" -v
```
