#!/bin/zsh
# 在这台Mac上安装后台小任务：每30分钟抓一次 GitHub 上抓不稳的公司。
# 装在 ~/Library/Application Support/job-alert ，不读邮箱密码。卸载：zsh mac_helper/uninstall.sh
# 上传用一把只能写这一个仓库的专用钥匙（部署密钥），不会过期，也不依赖 gh 登录。
set -e
HERE="${0:A:h:h}"; APP="$HOME/Library/Application Support/job-alert"; ID=job-alert.relay; PLIST="$HOME/Library/LaunchAgents/$ID.plist"
REPO="$(git -C "$HERE" remote get-url origin | sed -E 's#^.*github\.com(:443)?[:/]##; s#\.git$##')"
KEY="$APP/mac/key"
mkdir -p "$APP/mac" "$HOME/Library/LaunchAgents"
if [[ ! -f "$KEY" ]]; then ssh-keygen -q -t ed25519 -N "" -C "job-alert Mac" -f "$KEY"; fi
chmod 600 "$KEY"
# GitHub 的服务器指纹从它的官方接口取，防止连错地方
curl -fsS https://api.github.com/meta | /usr/bin/python3 -c 'import json,sys; [print("[ssh.github.com]:443", k) for k in json.load(sys.stdin)["ssh_keys"]]' > "$APP/mac/known_hosts.new" && mv "$APP/mac/known_hosts.new" "$APP/mac/known_hosts"
SSH="ssh -i '$KEY' -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -o StrictHostKeyChecking=yes -o 'UserKnownHostsFile=\"$APP/mac/known_hosts\"'"  # 路径里有空格，要多包一层引号
if ! GIT_SSH_COMMAND="$SSH" git ls-remote -q "ssh://git@ssh.github.com:443/$REPO.git" HEAD >/dev/null 2>&1; then
  echo "还差一步：把下面这行公钥加到仓库里，勾选 Allow write access，再重新运行这个脚本。"
  echo "网址：https://github.com/$REPO/settings/keys/new"
  echo; cat "$KEY.pub"; exit 1
fi
if [[ ! -d "$APP/.git" ]]; then git -C "$APP" init -q -b main; fi
git -C "$APP" remote remove origin 2>/dev/null || true
git -C "$APP" remote add origin "ssh://git@ssh.github.com:443/$REPO.git"
git -C "$APP" config core.sshCommand "$SSH"
git -C "$APP" config user.name "$(git -C "$HERE" config user.name)"
git -C "$APP" config user.email "$(git -C "$HERE" config user.email)"
git -C "$APP" fetch -q origin main && git -C "$APP" reset -q --hard FETCH_HEAD
PY="${PYTHON:-$(command -v python3)}"
[[ -x "$APP/.venv/bin/python" ]] || "$PY" -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --disable-pip-version-check requests pycryptodome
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
