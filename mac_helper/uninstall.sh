#!/bin/zsh
# 停掉并删除Mac上的后台小任务。GitHub那边不受影响，会改回自己抓。
ID=job-alert.relay; APP="$HOME/Library/Application Support/job-alert"
launchctl bootout "gui/$UID/$ID" 2>/dev/null
rm -f "$HOME/Library/LaunchAgents/$ID.plist"
[[ -f "$APP/tracker/relay.py" ]] && rm -rf "$APP"
echo "已卸载"
