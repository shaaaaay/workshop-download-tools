#!/usr/bin/env bash
set -euo pipefail

HOST_NAME="com.steam.workshop_packer"
REMOVED=0

for EDGE_DIR in \
  "$HOME/.config/microsoft-edge" \
  "$HOME/.config/microsoft-edge-beta" \
  "$HOME/.config/microsoft-edge-dev" \
  "$HOME/.config/microsoft-edge-canary"; do
  TARGET_FILE="$EDGE_DIR/NativeMessagingHosts/${HOST_NAME}.json"
  if [[ -f "$TARGET_FILE" ]]; then
    rm -f "$TARGET_FILE"
    echo "已移除: $TARGET_FILE"
    REMOVED=$((REMOVED + 1))
  fi
done

if [[ "$REMOVED" -eq 0 ]]; then
  echo "未发现已安装的 ${HOST_NAME}.json 配置。"
else
  echo "卸载完成（共移除 $REMOVED 个配置）。"
fi
