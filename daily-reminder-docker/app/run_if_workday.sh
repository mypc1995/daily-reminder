#!/bin/bash
# 容器版工作日检查脚本：工作日才推送
# 与生产版 run_if_workday.sh 逻辑一致，只是路径改为脚本自身目录
set -u
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

python3 -c "
import sys
from datetime import date
sys.path.insert(0, '$APP_DIR')
from holiday import holiday_manager

today = date.today()
sys.exit(0 if holiday_manager.is_send_day(today) else 1)
"
if [ $? -eq 0 ]; then
    python3 main.py send
else
    echo "$(date '+%Y-%m-%d %H:%M:%S'): 今天非工作日，跳过"
fi
