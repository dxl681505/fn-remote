#!/bin/bash
# ============================================================
# 飞牛NAS 远程控制 - 一键安装脚本
# 在飞牛OS / Ubuntu / Debian 上运行
# ============================================================
set -e

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
INSTALL_DIR="/opt/fn_remote"
SERVICE_NAME="fn-remote"
PYTHON="${PYTHON:-python3}"

echo "========================================"
echo "  飞牛NAS 远程控制 - 安装脚本"
echo "========================================"

# 检查 root
if [ "$EUID" -ne 0 ]; then
  echo "[!] 请使用 sudo 运行此脚本"
  exit 1
fi

# 1. 安装系统依赖
echo "[1/4] 安装系统依赖..."
apt-get update -qq
apt-get install -y -qq python3 python3-pip python3-venv || true

# 2. 创建虚拟环境并安装 Python 包
echo "[2/4] 安装 Python 依赖..."
mkdir -p "$INSTALL_DIR"
cp -r "$APP_DIR"/* "$INSTALL_DIR/"
cd "$INSTALL_DIR"

python3 -m venv venv
source venv/bin/activate
pip install -q -r requirements.txt

# 3. 创建配置文件
echo "[3/4] 创建配置..."

# 交互式设置密码
read -p "请输入登录用户名 [默认: admin]: " USERNAME
USERNAME=${USERNAME:-admin}

read -s -p "请输入登录密码 [默认: admin123]: " PASSWORD
PASSWORD=${PASSWORD:-admin123}
echo ""

read -p "请输入监听端口 [默认: 5000]: " PORT
PORT=${PORT:-5000}

cat > "$INSTALL_DIR/.env" << EOF
FN_USERNAME=$USERNAME
FN_PASSWORD=$PASSWORD
FN_PORT=$PORT
FN_HOST=0.0.0.0
FN_SECRET_KEY=$(head -c 32 /dev/urandom | base64)
EOF

# 4. 创建 systemd 服务
echo "[4/4] 注册系统服务..."

cat > "/etc/systemd/system/$SERVICE_NAME.service" << EOF
[Unit]
Description=飞牛NAS 远程控制
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$INSTALL_DIR
EnvironmentFile=$INSTALL_DIR/.env
ExecStart=$INSTALL_DIR/venv/bin/python $INSTALL_DIR/app.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "$SERVICE_NAME"
systemctl start "$SERVICE_NAME"

# 完成
echo ""
echo "========================================"
echo "  ✅ 安装完成!"
echo "========================================"
echo ""
echo "  访问地址: http://$(hostname -I | awk '{print $1}'):$PORT"
echo "  用户名:   $USERNAME"
echo "  密码:     $PASSWORD"
echo ""
echo "  管理命令:"
echo "    sudo systemctl status $SERVICE_NAME   # 查看状态"
echo "    sudo systemctl restart $SERVICE_NAME  # 重启"
echo "    sudo systemctl stop $SERVICE_NAME     # 停止"
echo "    sudo journalctl -u $SERVICE_NAME -f   # 查看日志"
echo ""
echo "========================================"
