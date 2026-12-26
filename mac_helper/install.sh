#!/bin/zsh
# 在这台Mac上安装后台小任务：每30分钟抓一次 GitHub 上抓不稳的公司。
# 装在 ~/Library/Application Support/job-alert ，不读邮箱密码。卸载：zsh mac_helper/uninstall.sh
set -e
HERE="${0:A:h:h}"; APP="$HOME/Library/Application Support/job-alert"; ID=job-alert.relay; PLIST="$HOME/Library/LaunchAgents/$ID.plist"
URL="$(git -C "$HERE" remote get-url origin)"
if [[ -d "$APP/.git" ]]; then git -C "$APP" fetch -q origin main && git -C "$APP" reset -q --hard FETCH_HEAD; else git clone -q -b main "$URL" "$APP"; fi
git -C "$APP" config user.name "$(git -C "$HERE" config user.name)"
git -C "$APP" config user.email "$(git -C "$HERE" config user.email)"
PY="${PYTHON:-$(command -v python3)}"
[[ -x "$APP/.venv/bin/python" ]] || "$PY" -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --disable-pip-version-check requests pycryptodome
mkdir -p "$HOME/Library/LaunchAgents" "$APP/mac"
cat > "$PLIST" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$ID</string>
<key>ProgramArguments</key><array><string>$APP/.venv/bin/python</string><string>-m</string><string>tracker.relay</string></array>
<key>WorkingDirectory</key><string>$APP</string>
<key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string><key>PYTHONIOENCODING</key><string>utf-8</string></dict>
<key>StartCalendarInterval</key><array><dict><key>Minute</key><integer>25</integer></dict><dict><key>Minute</key><integer>55</integer></dict></array>
<key>ProcessType</key><string>Background</string>
<key>StandardOutPath</key><string>$APP/mac/log.txt</string>
<key>StandardErrorPath</key><string>$APP/mac/log.txt</string>
</dict></plist>
P
launchctl bootout "gui/$UID/$ID" 2>/dev/null || true
# 旧任务停下来要几秒，等它退出再装新的
for i in {1..20}; do launchctl print "gui/$UID/$ID" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap "gui/$UID" "$PLIST" 2>/dev/null || { sleep 3; launchctl bootstrap "gui/$UID" "$PLIST"; }
echo "装好了。记录在 $APP/mac/log.txt"
