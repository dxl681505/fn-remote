#!/bin/bash
# 飞牛NAS 远程控制 - 快速启动脚本
# 适配地址: http://192.168.31.77:5000
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# 检测虚拟环境
if [ -d "venv" ]; then
    echo "[i] 使用虚拟环境 venv"
    source venv/bin/activate
fi

# 安装依赖
echo "[i] 检查依赖..."
pip install -q -r requirements.txt 2>/dev/null || pip install -r requirements.txt

# 导出环境变量
export FN_HOST="0.0.0.0"
export FN_PORT="${FN_PORT:-5000}"
export FN_NAS_ADDRESS="${FN_NAS_ADDRESS:-http://192.168.31.77}"

# 如果 .env 文件存在则加载
if [ -f ".env" ]; then
    echo "[i] 加载 .env 配置"
    export $(grep -v '^\s*#' .env | grep -v '^\s*$' | xargs)
fi

echo "[i] 启动服务..."
echo "[i] 手机访问: $FN_NAS_ADDRESS:$FN_PORT"
echo ""

python app.py