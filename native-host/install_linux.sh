#!/usr/bin/env bash
set -euo pipefail

HOST_NAME="com.steam.workshop_packer"
DEFAULT_EXTENSION_ID="dcacdikhdhdgjpbgpfikeecinkmkcebb"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST_SCRIPT="$SCRIPT_DIR/steam_workshop_packer.py"
MANIFEST_PATH="$SCRIPT_DIR/../extension/manifest.json"

if [[ ! -f "$HOST_SCRIPT" ]]; then
  echo "错误: 未找到 $HOST_SCRIPT" >&2
  exit 1
fi

chmod +x "$HOST_SCRIPT"

EXTENSION_ID="${1:-}"
if [[ -z "$EXTENSION_ID" && -f "$MANIFEST_PATH" ]]; then
  EXTENSION_ID="$(python3 -c '
import base64, hashlib, json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
    key = data.get("key", "")
    if key:
        der = base64.b64decode(key)
        digest = hashlib.sha256(der).hexdigest()[:32]
        print("".join(chr(ord("a") + int(c, 16)) for c in digest))
except Exception:
    pass
' "$MANIFEST_PATH")"
fi

if [[ -z "$EXTENSION_ID" ]]; then
  EXTENSION_ID="$DEFAULT_EXTENSION_ID"
fi

EXTENSION_ID="$(echo "$EXTENSION_ID" | tr -d '[:space:]')"
if [[ ! "$EXTENSION_ID" =~ ^[a-p]{32}$ ]]; then
  echo "错误: 扩展 ID 格式无效 ($EXTENSION_ID)，应为 32 位 a-p 字符。" >&2
  exit 1
fi

read -r -d '' MANIFEST_JSON <<EOF || true
{
  "name": "${HOST_NAME}",
  "description": "Steam Workshop Local Packer Native Messaging Host",
  "path": "${HOST_SCRIPT}",
  "type": "stdio",
  "allowed_origins": [
    "chrome-extension://${EXTENSION_ID}/"
  ]
}
EOF

INSTALLED=0
for EDGE_DIR in \
  "$HOME/.config/microsoft-edge" \
  "$HOME/.config/microsoft-edge-beta" \
  "$HOME/.config/microsoft-edge-dev" \
  "$HOME/.config/microsoft-edge-canary"; do
  if [[ -d "$EDGE_DIR" || "$EDGE_DIR" == "$HOME/.config/microsoft-edge" ]]; then
    TARGET_DIR="$EDGE_DIR/NativeMessagingHosts"
    mkdir -p "$TARGET_DIR"
    printf '%s\n' "$MANIFEST_JSON" > "$TARGET_DIR/${HOST_NAME}.json"
    echo "已写入 Native Messaging 配置: $TARGET_DIR/${HOST_NAME}.json"
    INSTALLED=$((INSTALLED + 1))
  fi
done

echo ""
echo "安装完成（已配置 $INSTALLED 个 Edge 目录，扩展 ID: $EXTENSION_ID）。"
echo "本地助手路径: $HOST_SCRIPT"

if command -v 7z >/dev/null 2>&1 || command -v 7zz >/dev/null 2>&1 || command -v 7za >/dev/null 2>&1; then
  echo "7Z 支持: 已检测到系统 7z 命令，支持 7Z 与 ZIP 格式。"
elif python3 -c "import importlib.util; exit(0 if importlib.util.find_spec('py7zr') else 1)" 2>/dev/null; then
  echo "7Z 支持: 已检测到 Python py7zr 模块，支持 7Z 与 ZIP 格式。"
else
  echo "提示: 当前未检测到 7z 命令或 py7zr 模块，默认支持 ZIP 格式；如需 7Z 格式，请安装 7zip（如 sudo apt install 7zip / sudo pacman -S 7zip）或运行 pip install py7zr。"
fi
