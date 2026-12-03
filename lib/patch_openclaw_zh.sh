#!/bin/bash
# 将 OpenClaw 服务端回执文案中文化（微信 ClawBot 收到的提示）。
# npm 升级 openclaw 会覆盖 dist，升级后重新执行本脚本即可；执行后需重启网关。
set -e
DIST="${OPENCLAW_DIST:-/root/.nvm/versions/node/v22.23.1/lib/node_modules/openclaw/dist}"

python3 - "$DIST" <<'PY'
import os, sys
dist = sys.argv[1]
mapping = {
    '✅ New session started.': '✅ 新会话已开始。',
    '✅ Session reset.': '✅ 会话已重置。',
    '✅ ACP session reset in place.': '✅ ACP 会话已就地重置。',
    '⚠️ ACP session reset failed. Check /acp status and try again.': '⚠️ ACP 会话重置失败，请检查 /acp 状态后重试。',
    'Gateway restarted before the follow-up ran; send the follow-up message again.': '网关在后续操作执行前已重启，请重新发送该消息。',
}
changed = []
for name in os.listdir(dist):
    if not name.endswith('.js'):
        continue
    path = os.path.join(dist, name)
    try:
        text = open(path, encoding='utf-8').read()
    except (OSError, UnicodeDecodeError):
        continue
    new = text
    for en, zh in mapping.items():
        new = new.replace(en, zh)
    if new != text:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(new)
        changed.append(name)
print('已中文化文件:', ', '.join(changed) if changed else '无（已是中文或未找到目标）')
PY
