"""
飞牛NAS 远程控制 - Web App
基于 Flask 的移动端远程管理工具
"""

import os
import time
import json
import subprocess
import platform
import shutil
import ssl
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path

import psutil
from flask import (
    Flask, render_template, request, jsonify,
    session, redirect, url_for, send_file
)

# ============================================================
# 配置
# ============================================================
CONFIG = {
    "SECRET_KEY": os.environ.get("FN_SECRET_KEY", os.urandom(24).hex()),
    "USERNAME": os.environ.get("FN_USERNAME", "admin"),
    "PASSWORD": os.environ.get("FN_PASSWORD", "admin123"),
    "HOST": os.environ.get("FN_HOST", "0.0.0.0"),
    "PORT": int(os.environ.get("FN_PORT", 5000)),
    "DEBUG": os.environ.get("FN_DEBUG", "false").lower() == "true",
    "ALLOWED_PATHS": os.environ.get("FN_ALLOWED_PATHS", "/volume1,/volume2,/var/lib/docker").split(","),
    "DOCKER_SOCKET": "/var/run/docker.sock",
    "SSL_CERT": os.environ.get("FN_SSL_CERT", ""),
    "SSL_KEY": os.environ.get("FN_SSL_KEY", ""),
    "SSL_SELFSIGNED": os.environ.get("FN_SSL_SELFSIGNED", "false").lower() == "true",
    "NAS_ADDRESS": os.environ.get("FN_NAS_ADDRESS", "http://192.168.31.77"),
}

# 网络速度跟踪（用于计算实时带宽）
_net_prev = psutil.net_io_counters()
_net_prev_time = time.time()

# 磁盘 I/O 跟踪
_disk_prev = psutil.disk_io_counters()
_disk_prev_time = time.time()

app = Flask(__name__)
app.secret_key = CONFIG["SECRET_KEY"]


# ============================================================
# 认证装饰器
# ============================================================
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get("logged_in"):
            if request.is_json:
                return jsonify({"error": "未登录"}), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated_function


# ============================================================
# 路由 - 页面
# ============================================================
@app.route("/")
@login_required
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        data = request.get_json() or {}
        username = data.get("username", "")
        password = data.get("password", "")
        if username == CONFIG["USERNAME"] and password == CONFIG["PASSWORD"]:
            session["logged_in"] = True
            session["login_time"] = datetime.now().isoformat()
            return jsonify({"success": True})
        return jsonify({"error": "用户名或密码错误"}), 401
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ============================================================
# API - 系统信息
# ============================================================
@app.route("/api/system/info")
@login_required
def system_info():
    """获取系统基本信息"""
    boot_time = datetime.fromtimestamp(psutil.boot_time())
    uptime_seconds = time.time() - psutil.boot_time()
    days, remainder = divmod(uptime_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, _ = divmod(remainder, 60)
    uptime_str = f"{int(days)}天 {int(hours)}时 {int(minutes)}分"

    # 尝试获取主机名
    hostname = platform.node()
    system = platform.system()
    release = platform.release()

    # CPU 温度 (Linux)
    temp = None
    try:
        if os.path.exists("/sys/class/thermal/thermal_zone0/temp"):
            with open("/sys/class/thermal/thermal_zone0/temp") as f:
                temp = round(int(f.read().strip()) / 1000, 1)
    except Exception:
        pass

    return jsonify({
        "hostname": hostname,
        "system": f"{system} {release}",
        "uptime": uptime_str,
        "boot_time": boot_time.strftime("%Y-%m-%d %H:%M:%S"),
        "cpu_temp": temp,
    })


@app.route("/api/system/usage")
@login_required
def system_usage():
    """获取CPU、内存、磁盘实时使用率"""
    cpu_percent = psutil.cpu_percent(interval=0.5)
    cpu_count = psutil.cpu_count()
    cpu_freq = psutil.cpu_freq()

    mem = psutil.virtual_memory()
    disk_partitions = []

    for part in psutil.disk_partitions():
        # 只显示物理磁盘和允许的路径
        if "loop" in part.device or "snap" in part.device:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
            if usage.total > 0:
                disk_partitions.append({
                    "device": part.device,
                    "mount": part.mountpoint,
                    "fstype": part.fstype,
                    "total": usage.total,
                    "used": usage.used,
                    "free": usage.free,
                    "percent": usage.percent,
                })
        except Exception:
            continue

    # 网络 I/O + 实时速率
    net = psutil.net_io_counters()
    global _net_prev, _net_prev_time
    now = time.time()
    elapsed = now - _net_prev_time
    down_speed = (net.bytes_recv - _net_prev.bytes_recv) / elapsed if elapsed else 0
    up_speed = (net.bytes_sent - _net_prev.bytes_sent) / elapsed if elapsed else 0
    _net_prev, _net_prev_time = net, now

    # 磁盘 I/O 速率
    global _disk_prev, _disk_prev_time
    disk_now = psutil.disk_io_counters()
    delapsed = time.time() - _disk_prev_time
    d_read_speed = (disk_now.read_bytes - _disk_prev.read_bytes) / delapsed if delapsed else 0
    d_write_speed = (disk_now.write_bytes - _disk_prev.write_bytes) / delapsed if delapsed else 0
    _disk_prev, _disk_prev_time = disk_now, time.time()

    # 负载
    load_avg = []
    try:
        load_avg = os.getloadavg()
    except Exception:
        pass

    return jsonify({
        "cpu": {
            "percent": cpu_percent,
            "count": cpu_count,
            "freq": round(cpu_freq.current, 0) if cpu_freq else 0,
        },
        "memory": {
            "total": mem.total,
            "available": mem.available,
            "used": mem.used,
            "percent": mem.percent,
        },
        "disks": disk_partitions,
        "disk_io": {
            "read_speed": d_read_speed,
            "write_speed": d_write_speed,
            "read_bytes": disk_now.read_bytes,
            "write_bytes": disk_now.write_bytes,
        },
        "network": {
            "bytes_sent": net.bytes_sent,
            "bytes_recv": net.bytes_recv,
            "down_speed": down_speed,
            "up_speed": up_speed,
        },
        "load_avg": [round(l, 2) for l in load_avg] if load_avg else [],
        "time": datetime.now().strftime("%H:%M:%S"),
    })


@app.route("/api/system/processes")
@login_required
def system_processes():
    """获取进程列表 (按CPU排序, top 30)"""
    processes = []
    for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent", "status"]):
        try:
            info = proc.info
            processes.append(info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    processes.sort(key=lambda p: (p.get("cpu_percent") or 0), reverse=True)
    return jsonify({"processes": processes[:50]})


@app.route("/api/system/action", methods=["POST"])
@login_required
def system_action():
    """执行系统操作: shutdown / reboot / sleep"""
    data = request.get_json() or {}
    action = data.get("action", "")

    if action == "shutdown":
        subprocess.run(["shutdown", "-h", "now"], timeout=5)
        return jsonify({"message": "正在关机..."})
    elif action == "reboot":
        subprocess.run(["shutdown", "-r", "now"], timeout=5)
        return jsonify({"message": "正在重启..."})
    elif action == "sleep":
        subprocess.run(["systemctl", "suspend"], timeout=5)
        return jsonify({"message": "正在休眠..."})
    return jsonify({"error": "未知操作"}), 400


@app.route("/api/system/password", methods=["POST"])
@login_required
def change_password():
    """修改登录密码"""
    data = request.get_json() or {}
    old = data.get("old_password", "")
    new = data.get("new_password", "")
    if not old or not new:
        return jsonify({"error": "请提供旧密码和新密码"}), 400
    if old != CONFIG["PASSWORD"]:
        return jsonify({"error": "旧密码错误"}), 403
    if len(new) < 4:
        return jsonify({"error": "新密码至少4个字符"}), 400
    CONFIG["PASSWORD"] = new
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    try:
        if os.path.exists(env_path):
            with open(env_path, "r") as f:
                content = f.read()
            content = content.replace(f"FN_PASSWORD={old}", f"FN_PASSWORD={new}")
            with open(env_path, "w") as f:
                f.write(content)
    except Exception:
        pass
    return jsonify({"message": "密码已修改"})


@app.route("/api/network/scan")
@login_required
def network_scan():
    """扫描局域网活跃设备"""
    devices = []
    try:
        import ipaddress
        addrs = psutil.net_if_addrs()
        local_ip = None
        netmask = None
        for name, addr_list in addrs.items():
            for addr in addr_list:
                if addr.family == 2 and not addr.address.startswith("127."):
                    local_ip = addr.address
                    netmask = addr.netmask
                    break
            if local_ip:
                break
        if local_ip and netmask:
            network = ipaddress.IPv4Network(f"{local_ip}/{netmask}", strict=False)
            hosts = [str(h) for h in network.hosts() if str(h) != local_ip][:254]
            for host in hosts:
                r = subprocess.run(
                    ["ping", "-c", "1", "-W", "1", host],
                    capture_output=True, text=True, timeout=2
                )
                if r.returncode == 0:
                    name = host
                    try:
                        nr = subprocess.run(
                            ["nslookup", host], capture_output=True, text=True, timeout=3
                        )
                        for line in nr.stdout.split("\n"):
                            if "name = " in line:
                                name = line.split("name = ")[1].strip().rstrip(".")
                                break
                    except Exception:
                        pass
                    devices.append({"ip": host, "hostname": name, "reachable": True})
    except Exception:
        pass
    return jsonify({"devices": devices, "count": len(devices)})


@app.route("/api/files/preview")
@login_required
def file_preview():
    """预览文本文件内容"""
    path = request.args.get("path", "")
    if not os.path.isfile(path):
        return jsonify({"error": "文件不存在"}), 404
    allowed = any(os.path.abspath(path).startswith(os.path.abspath(p)) for p in CONFIG["ALLOWED_PATHS"])
    if not allowed:
        return jsonify({"error": "无权访问"}), 403
    text_extensions = {".txt", ".md", ".py", ".js", ".ts", ".html", ".css", ".json", ".xml",
                       ".yaml", ".yml", ".conf", ".cfg", ".ini", ".log", ".sh", ".bash",
                       ".env", ".sql", ".csv", ".toml", ".rst", ".properties"}
    ext = os.path.splitext(path)[1].lower()
    if ext not in text_extensions:
        import mimetypes
        mime_type, _ = mimetypes.guess_type(path)
        if mime_type and not mime_type.startswith("text/"):
            return jsonify({"error": "不支持预览该文件类型", "binary": True}), 400
    try:
        max_size = 1024 * 512
        size = os.path.getsize(path)
        if size > max_size:
            return jsonify({"error": f"文件过大 ({readable_size_util(size)})"}), 400
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return jsonify({
            "name": os.path.basename(path),
            "path": path,
            "size": size,
            "content": content,
            "lines": content.count("\n") + 1,
        })
    except Exception as e:
        return jsonify({"error": f"读取失败: {str(e)}"}), 500


def readable_size_util(bytes_val):
    for unit in ["B", "KB", "MB", "GB"]:
        if bytes_val < 1024:
            return f"{bytes_val:.1f} {unit}"
        bytes_val /= 1024
    return f"{bytes_val:.1f} TB"


# ============================================================
# API - 文件管理
# ============================================================
@app.route("/api/files/list")
@login_required
def file_list():
    """列出目录内容"""
    path = request.args.get("path", "/")
    # 安全检查：不允许越界访问
    allowed = False
    for p in CONFIG["ALLOWED_PATHS"]:
        p = os.path.abspath(p)
        if os.path.abspath(path).startswith(p):
            allowed = True
            break

    if not allowed:
        return jsonify({"error": "无权访问该路径", "allowed_paths": CONFIG["ALLOWED_PATHS"]}), 403

    try:
        entries = []
        with os.scandir(path) as it:
            for entry in sorted(it, key=lambda e: (not e.is_dir(), e.name.lower())):
                try:
                    stat = entry.stat()
                    entries.append({
                        "name": entry.name,
                        "path": entry.path,
                        "is_dir": entry.is_dir(),
                        "size": stat.st_size,
                        "mtime": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                        "mode": stat.st_mode,
                    })
                except OSError:
                    continue
        parent = os.path.dirname(os.path.abspath(path)) if path != "/" else None
        return jsonify({"path": path, "parent": parent, "entries": entries})
    except PermissionError:
        return jsonify({"error": "权限不足"}), 403
    except FileNotFoundError:
        return jsonify({"error": "目录不存在"}), 404


@app.route("/api/files/download")
@login_required
def file_download():
    """下载文件"""
    path = request.args.get("path", "")
    if not os.path.isfile(path):
        return jsonify({"error": "文件不存在"}), 404
    # 安全检查
    allowed = any(os.path.abspath(path).startswith(os.path.abspath(p)) for p in CONFIG["ALLOWED_PATHS"])
    if not allowed:
        return jsonify({"error": "无权访问"}), 403
    try:
        name = os.path.basename(path)
        return send_file(path, as_attachment=True, download_name=name)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/files/delete", methods=["POST"])
@login_required
def file_delete():
    """删除文件或空目录"""
    data = request.get_json() or {}
    path = data.get("path", "")
    allowed = any(os.path.abspath(path).startswith(os.path.abspath(p)) for p in CONFIG["ALLOWED_PATHS"])
    if not allowed:
        return jsonify({"error": "无权访问"}), 403
    try:
        if os.path.isdir(path):
            os.rmdir(path)  # 只删除空目录
        else:
            os.remove(path)
        return jsonify({"message": f"已删除: {os.path.basename(path)}"})
    except OSError as e:
        return jsonify({"error": f"删除失败: {str(e)}"}), 500


@app.route("/api/files/search")
@login_required
def file_search():
    """搜索文件"""
    query = request.args.get("q", "").strip()
    path = request.args.get("path", "/")
    if not query:
        return jsonify({"results": []})
    results = []
    try:
        for root, dirs, files in os.walk(path):
            # 跳过隐藏目录
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in files + dirs:
                if query.lower() in name.lower():
                    full = os.path.join(root, name)
                    try:
                        stat = os.stat(full)
                        results.append({
                            "name": name,
                            "path": full,
                            "is_dir": os.path.isdir(full),
                            "size": stat.st_size,
                        })
                    except OSError:
                        pass
                    if len(results) >= 100:
                        return jsonify({"results": results, "query": query, "truncated": True})
    except Exception:
        pass
    return jsonify({"results": results, "query": query})


@app.route("/api/files/rename", methods=["POST"])
@login_required
def file_rename():
    """重命名文件/目录"""
    data = request.get_json() or {}
    path = data.get("path", "")
    new_name = data.get("new_name", "")
    if not path or not new_name:
        return jsonify({"error": "参数不足"}), 400
    parent = os.path.dirname(path)
    new_path = os.path.join(parent, new_name)
    try:
        os.rename(path, new_path)
        return jsonify({"message": f"已重命名为 {new_name}"})
    except OSError as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/files/mkdir", methods=["POST"])
@login_required
def file_mkdir():
    """创建目录"""
    data = request.get_json() or {}
    path = data.get("path", "")
    name = data.get("name", "")
    target = os.path.join(path, name)
    try:
        os.makedirs(target, exist_ok=True)
        return jsonify({"message": f"已创建: {name}"})
    except OSError as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/files/upload", methods=["POST"])
@login_required
def file_upload():
    """上传文件"""
    dest = request.form.get("path", "/tmp")
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "未选择文件"}), 400
    try:
        save_path = os.path.join(dest, file.filename)
        file.save(save_path)
        return jsonify({"message": f"已上传: {file.filename}"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/files/info")
@login_required
def file_info():
    """获取文件/目录详情"""
    path = request.args.get("path", "")
    try:
        stat = os.stat(path)
        return jsonify({
            "name": os.path.basename(path),
            "path": path,
            "is_dir": os.path.isdir(path),
            "size": stat.st_size,
            "mtime": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "atime": datetime.fromtimestamp(stat.st_atime).strftime("%Y-%m-%d %H:%M"),
            "mode": oct(stat.st_mode)[-3:],
        })
    except FileNotFoundError:
        return jsonify({"error": "文件不存在"}), 404


@app.route("/api/system/services")
@login_required
def system_services():
    """获取关键系统服务状态"""
    services_to_check = [
        "smbd",          # Samba
        "nmbd",          # NetBIOS
        "nginx",         # Web服务
        "docker",        # Docker
        "ssh",           # SSH
        "cron",          # 计划任务
        "nfs-kernel-server",  # NFS
        "avahi-daemon",  # 网络发现
    ]

    results = []
    for svc in services_to_check:
        try:
            r = subprocess.run(
                ["systemctl", "is-active", svc],
                capture_output=True, text=True, timeout=5
            )
            active = r.stdout.strip() == "active"
            results.append({"name": svc, "active": active, "status": r.stdout.strip()})
        except Exception:
            results.append({"name": svc, "active": False, "status": "unknown"})
    return jsonify({"services": results})


@app.route("/api/system/service/action", methods=["POST"])
@login_required
def service_action():
    """启停服务"""
    data = request.get_json() or {}
    name = data.get("name", "")
    action = data.get("action", "restart")  # start / stop / restart

    try:
        r = subprocess.run(
            ["systemctl", action, name],
            capture_output=True, text=True, timeout=30
        )
        if r.returncode == 0:
            return jsonify({"message": f"{action} {name} 成功"})
        else:
            return jsonify({"error": r.stderr.strip()}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ============================================================
# API - Docker
# ============================================================
@app.route("/api/docker/containers")
@login_required
def docker_containers():
    """获取Docker容器列表 (通过docker CLI)"""
    try:
        r = subprocess.run(
            ["docker", "ps", "-a", "--format", json.dumps({
                "id": "{{.ID}}",
                "name": "{{.Names}}",
                "image": "{{.Image}}",
                "status": "{{.Status}}",
                "state": "{{.State}}",
                "ports": "{{.Ports}}",
                "created": "{{.CreatedAt}}",
            })],
            capture_output=True, text=True, timeout=10
        )
        containers = []
        for line in r.stdout.strip().split("\n"):
            if line:
                containers.append(json.loads(line))
        return jsonify({"containers": containers})
    except FileNotFoundError:
        return jsonify({"error": "Docker 未安装或未运行", "containers": []})
    except Exception as e:
        return jsonify({"error": str(e), "containers": []})


@app.route("/api/docker/container/action", methods=["POST"])
@login_required
def docker_container_action():
    """启停Docker容器"""
    data = request.get_json() or {}
    cid = data.get("id", "")
    action = data.get("action", "restart")  # start / stop / restart / pause / unpause

    try:
        r = subprocess.run(
            ["docker", action, cid],
            capture_output=True, text=True, timeout=30
        )
        if r.returncode == 0:
            return jsonify({"message": f"容器 {cid[:12]} {action} 成功"})
        else:
            return jsonify({"error": r.stderr.strip()}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/docker/stats")
@login_required
def docker_stats():
    """获取Docker资源使用概览"""
    try:
        r = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", json.dumps({
                "name": "{{.Name}}",
                "cpu": "{{.CPUPerc}}",
                "mem": "{{.MemPerc}}",
                "mem_usage": "{{.MemUsage}}",
                "net": "{{.NetIO}}",
                "block": "{{.BlockIO}}",
                "pids": "{{.PIDs}}",
            })],
            capture_output=True, text=True, timeout=10
        )
        stats = []
        for line in r.stdout.strip().split("\n"):
            if line:
                try:
                    stats.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return jsonify({"stats": stats})
    except Exception:
        return jsonify({"stats": []})


@app.route("/api/docker/logs", methods=["GET"])
@login_required
def docker_logs():
    """获取容器日志"""
    cid = request.args.get("id", "")
    tail = int(request.args.get("tail", 50))
    if not cid:
        return jsonify({"error": "请指定容器ID"}), 400
    try:
        r = subprocess.run(
            ["docker", "logs", "--tail", str(tail), "--timestamps", cid],
            capture_output=True, text=True, timeout=10
        )
        logs = r.stdout.strip().split("\n") if r.stdout.strip() else [r.stderr.strip()] if r.stderr.strip() else ["(无日志)"]
        return jsonify({"logs": logs, "container": cid[:12]})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/docker/images")
@login_required
def docker_images():
    """获取Docker镜像列表"""
    try:
        r = subprocess.run(
            ["docker", "images", "--format", json.dumps({
                "repo": "{{.Repository}}",
                "tag": "{{.Tag}}",
                "id": "{{.ID}}",
                "size": "{{.Size}}",
                "created": "{{.CreatedAt}}",
            })],
            capture_output=True, text=True, timeout=10
        )
        images = []
        for line in r.stdout.strip().split("\n"):
            if line:
                try:
                    images.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return jsonify({"images": images})
    except Exception:
        return jsonify({"images": []})


# ============================================================
# API - 存储
# ============================================================
@app.route("/api/storage/volumes")
@login_required
def storage_volumes():
    """显示存储卷/RAID状态 (尝试读取飞牛OS特有信息)"""
    info = {"volumes": [], "md_stat": None}

    # 尝试读 mdstat (软RAID)
    try:
        with open("/proc/mdstat") as f:
            info["md_stat"] = f.read()
    except Exception:
        pass

    # 尝试调用飞牛OS的存储工具 (如果存在)
    for tool in ["/usr/bin/fnstorage", "/usr/sbin/fnstorage"]:
        if os.path.exists(tool):
            try:
                r = subprocess.run(
                    [tool, "list"], capture_output=True, text=True, timeout=10
                )
                info["fnstorage"] = r.stdout
            except Exception:
                pass

    # 磁盘信息
    disks = []
    for part in psutil.disk_partitions():
        if "loop" in part.device:
            continue
        disks.append({
            "device": part.device,
            "mount": part.mountpoint,
            "fstype": part.fstype,
        })

    info["disks"] = disks
    return jsonify(info)


# ============================================================
# API - 网络
# ============================================================
@app.route("/api/network/interfaces")
@login_required
def network_interfaces():
    """获取网络接口信息"""
    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    interfaces = []

    for name, addr_list in addrs.items():
        iface = {
            "name": name,
            "isup": stats[name].isup if name in stats else False,
            "speed": stats[name].speed if name in stats else 0,
            "addrs": [],
        }
        for addr in addr_list:
            iface["addrs"].append({
                "family": str(addr.family),
                "address": addr.address,
                "netmask": addr.netmask,
            })
        interfaces.append(iface)

    return jsonify({"interfaces": interfaces})


# ============================================================
# API - 日志
# ============================================================
@app.route("/api/system/logs", methods=["GET"])
@login_required
def system_logs():
    """获取系统日志摘要"""
    lines = int(request.args.get("lines", 50))
    source = request.args.get("source", "syslog")  # syslog / dmesg / journal

    try:
        if source == "dmesg":
            r = subprocess.run(
                ["dmesg", "--level=err,warn", "--human"],
                capture_output=True, text=True, timeout=10
            )
            logs = r.stdout.strip().split("\n")[-lines:]
        elif source == "journal":
            r = subprocess.run(
                ["journalctl", "-n", str(lines), "--no-pager", "-p", "err"],
                capture_output=True, text=True, timeout=10
            )
            logs = r.stdout.strip().split("\n")[-lines:]
        else:
            log_files = ["/var/log/syslog", "/var/log/messages"]
            log_content = ""
            for lf in log_files:
                if os.path.exists(lf):
                    r = subprocess.run(
                        ["tail", "-n", str(lines), lf],
                        capture_output=True, text=True, timeout=10
                    )
                    log_content = r.stdout
                    break
            logs = log_content.strip().split("\n") if log_content else ["无系统日志"]
        return jsonify({"logs": logs, "source": source})
    except Exception as e:
        return jsonify({"error": str(e), "logs": []}), 500


# ============================================================
# API - 系统更新
# ============================================================
@app.route("/api/system/updates")
@login_required
def check_updates():
    """检查系统更新"""
    try:
        r = subprocess.run(
            ["apt", "list", "--upgradable", "-q"],
            capture_output=True, text=True, timeout=30
        )
        packages = []
        for line in r.stdout.strip().split("\n"):
            if "/" in line and "..." not in line:
                parts = line.split()
                if len(parts) >= 2:
                    packages.append({
                        "package": parts[0].split("/")[0],
                        "version": parts[1].strip("()") if len(parts) > 1 else "",
                    })
        return jsonify({"updates": packages, "count": len(packages)})
    except FileNotFoundError:
        return jsonify({"error": "apt 不可用", "updates": [], "count": 0})
    except Exception as e:
        return jsonify({"error": str(e), "updates": [], "count": 0})


# ============================================================
# API - 下载管理 (Transmission RPC / qBittorrent Web UI)
# ============================================================
TRANSMISSION_RPC = os.environ.get("FN_TR_RPC", "http://localhost:9091/transmission/rpc")
TRANSMISSION_USER = os.environ.get("FN_TR_USER", "")
TRANSMISSION_PASS = os.environ.get("FN_TR_PASS", "")
QB_URL = os.environ.get("FN_QB_URL", "http://localhost:8080")
QB_USER = os.environ.get("FN_QB_USER", "admin")
QB_PASS = os.environ.get("FN_QB_PASS", "adminadmin")

def _transmission_request(data):
    """向 Transmission RPC 发送请求"""
    try:
        session_req = requests.Session()
        if TRANSMISSION_USER:
            session_req.auth = (TRANSMISSION_USER, TRANSMISSION_PASS)
        # 先获取 session-id
        r = session_req.get(TRANSMISSION_RPC, timeout=5)
        sid = r.headers.get("X-Transmission-Session-Id", "")
        session_req.headers.update({"X-Transmission-Session-Id": sid})
        r2 = session_req.post(TRANSMISSION_RPC, json=data, timeout=10)
        return r2.json() if r2.ok else None
    except Exception:
        return None

@app.route("/api/downloads")
@login_required
def check_downloads():
    """检测下载服务并获取活动下载列表"""
    result = {"services": [], "torrents": []}

    # ---- Transmission ----
    tr_active = False
    tr_resp = _transmission_request({
        "method": "session-stats",
        "tag": 1,
    })
    if tr_resp and "arguments" in tr_resp:
        tr_active = True
        # 获取种子列表
        torrents = _transmission_request({
            "method": "torrent-get",
            "tag": 2,
            "arguments": {
                "fields": ["id", "name", "percentDone", "rateDownload", "rateUpload",
                           "totalSize", "downloadedEver", "uploadedEver", "status",
                           "errorString", "eta", "addedDate"],
            }
        })
        if torrents and "arguments" in torrents:
            for t in torrents["arguments"].get("torrents", []):
                pct = round((t.get("percentDone") or 0) * 100, 1)
                status_map = {0: "停止", 1: "等待", 2: "校验", 3: "下载中", 4: "做种", 5: "排队"}
                result["torrents"].append({
                    "source": "transmission",
                    "name": t["name"],
                    "progress": pct,
                    "downSpeed": t.get("rateDownload", 0),
                    "upSpeed": t.get("rateUpload", 0),
                    "totalSize": t.get("totalSize", 0),
                    "downloaded": t.get("downloadedEver", 0),
                    "status": status_map.get(t.get("status"), "未知"),
                    "error": t.get("errorString", ""),
                    "eta": t.get("eta", -1),
                })

    result["services"].append({"name": "Transmission", "active": tr_active})

    # ---- qBittorrent ----
    qb_active = False
    try:
        qb_session = requests.Session()
        qb_session.post(f"{QB_URL}/api/v2/auth/login",
                        data={"username": QB_USER, "password": QB_PASS}, timeout=5)
        qb_info = qb_session.get(f"{QB_URL}/api/v2/transfer/info", timeout=5)
        if qb_info.ok:
            qb_active = True
            qb_torrents = qb_session.get(
                f"{QB_URL}/api/v2/torrents/info",
                params={"filter": "active"},
                timeout=10
            )
            if qb_torrents.ok:
                for t in qb_torrents.json():
                    result["torrents"].append({
                        "source": "qbittorrent",
                        "name": t.get("name", ""),
                        "progress": round(t.get("progress", 0) * 100, 1),
                        "downSpeed": t.get("dlspeed", 0),
                        "upSpeed": t.get("upspeed", 0),
                        "totalSize": t.get("total_size", 0),
                        "downloaded": t.get("downloaded", 0),
                        "state": t.get("state", ""),
                        "eta": t.get("eta", -1),
                    })
    except Exception:
        pass

    result["services"].append({"name": "qBittorrent", "active": qb_active})
    return jsonify(result)


@app.route("/api/downloads/tr/add", methods=["POST"])
@login_required
def transmission_add():
    """通过 Transmission 添加下载任务"""
    data = request.get_json() or {}
    url = data.get("url", "")
    if not url:
        return jsonify({"error": "请提供磁力链接或下载地址"}), 400
    result = _transmission_request({
        "method": "torrent-add",
        "arguments": {"filename": url},
    })
    if result and result.get("result") == "success":
        return jsonify({"message": "下载任务已添加"})
    return jsonify({"error": "添加失败", "detail": result}), 500


# ============================================================
# API - NAS 特有信息
# ============================================================
@app.route("/api/nas/info")
@login_required
def nas_info():
    """获取飞牛OS特有信息"""
    info = {"fnos_version": None, "fnos_edition": None}

    # 尝试多种方式获取飞牛OS版本
    version_files = [
        "/etc/fn-release",
        "/etc/fnos-release",
        "/etc/os-release",
    ]
    for vf in version_files:
        if os.path.exists(vf):
            try:
                with open(vf) as f:
                    content = f.read()
                    for line in content.split("\n"):
                        if "=" in line:
                            k, v = line.strip().split("=", 1)
                            v = v.strip('"')
                            if "version" in k.lower():
                                info["fnos_version"] = v
                            elif "name" in k.lower():
                                info["fnos_edition"] = v
            except Exception:
                pass

    # 尝试调用飞牛OS命令
    for cmd_candidate in ["fninfo", "fnos-cli", "fnhelper"]:
        try:
            r = subprocess.run(
                ["which", cmd_candidate],
                capture_output=True, text=True, timeout=5
            )
            if r.stdout.strip():
                info["cli_tools"] = info.get("cli_tools", []) + [cmd_candidate]
        except Exception:
            pass

    # 系统负载概要
    try:
        load1, load5, load15 = os.getloadavg()
        info["load"] = {"1min": round(load1, 2), "5min": round(load5, 2), "15min": round(load15, 2)}
    except Exception:
        pass

    info["nas_address"] = CONFIG["NAS_ADDRESS"]
    info["web_port"] = CONFIG["PORT"]

    return jsonify(info)


# ============================================================
# API - 媒体服务器检测
# ============================================================
@app.route("/api/media/servers")
@login_required
def media_servers():
    """检测常见的媒体服务器"""
    servers = []

    # Jellyfin
    for port in [8096, 8920]:
        try:
            r = requests.get(f"http://localhost:{port}/system/info/public", timeout=3)
            if r.ok:
                data = r.json()
                servers.append({
                    "name": "Jellyfin",
                    "port": port,
                    "version": data.get("Version", ""),
                    "active": True,
                })
                break
        except Exception:
            pass

    # Plex
    try:
        r = requests.get("http://localhost:32400/identity", timeout=3)
        if r.ok:
            import xml.etree.ElementTree as ET
            root = ET.fromstring(r.text)
            servers.append({
                "name": "Plex",
                "port": 32400,
                "version": root.get("version", ""),
                "active": True,
            })
    except Exception:
        pass

    # Emby
    for port in [8096, 8920]:
        if port in [s.get("port") for s in servers]:
            continue
        try:
            r = requests.get(f"http://localhost:{port}/emby/system/info/public", timeout=3)
            if r.ok:
                servers.append({
                    "name": "Emby",
                    "port": port,
                    "version": r.json().get("Version", ""),
                    "active": True,
                })
                break
        except Exception:
            pass

    # Tautulli
    try:
        r = requests.get("http://localhost:8181/", timeout=3)
        if r.ok:
            servers.append({"name": "Tautulli", "port": 8181, "active": True})
    except Exception:
        pass

    return jsonify({"servers": servers})


# ============================================================
# API - 磁盘健康 (S.M.A.R.T.)
# ============================================================
@app.route("/api/storage/smart")
@login_required
def disk_smart():
    """获取磁盘S.M.A.R.T.健康信息"""
    disks = []

    # 尝试 smartctl
    try:
        r = subprocess.run(
            ["smartctl", "--scan"],
            capture_output=True, text=True, timeout=10
        )
        for line in r.stdout.strip().split("\n"):
            if not line.strip():
                continue
            parts = line.split()
            dev = parts[0] if parts else ""
            if dev:
                try:
                    sr = subprocess.run(
                        ["smartctl", "-H", dev],
                        capture_output=True, text=True, timeout=15
                    )
                    healthy = "PASSED" in sr.stdout or "passed" in sr.stdout.lower()
                    temp_r = subprocess.run(
                        ["smartctl", "-A", dev],
                        capture_output=True, text=True, timeout=15
                    )
                    temp = None
                    for tline in temp_r.stdout.split("\n"):
                        if "Temperature_Celsius" in tline:
                            parts = tline.split()
                            if len(parts) >= 10:
                                try: temp = int(parts[9])
                                except: pass
                    disks.append({
                        "device": dev,
                        "healthy": healthy,
                        "temp": temp,
                    })
                except Exception:
                    disks.append({"device": dev, "healthy": None, "temp": None})
    except FileNotFoundError:
        # 回退到读取 /sys/block
        try:
            for bd in os.listdir("/sys/block"):
                if bd.startswith(("sd", "nvme", "hd")):
                    dev_path = f"/dev/{bd}"
                    temp = None
                    try:
                        tp = f"/sys/block/{bd}/device/temp"
                        if os.path.exists(tp):
                            with open(tp) as f:
                                temp = round(int(f.read().strip()) / 1000, 1)
                    except Exception:
                        pass
                    disks.append({"device": dev_path, "healthy": None, "temp": temp})
        except Exception:
            pass
    except Exception:
        pass

    return jsonify({"disks": disks})


# ============================================================
# API - SSL 证书管理
# ============================================================
@app.route("/api/system/ssl/status")
@login_required
def ssl_status():
    """检查SSL状态"""
    cert_path = CONFIG["SSL_CERT"]
    key_path = CONFIG["SSL_KEY"]
    info = {"enabled": bool(cert_path and key_path), "selfsigned": CONFIG["SSL_SELFSIGNED"]}
    if cert_path and os.path.exists(cert_path):
        info["cert_exists"] = True
        try:
            from cryptography import x509
            from cryptography.hazmat.backends import default_backend
            with open(cert_path, "rb") as f:
                cert = x509.load_pem_x509_certificate(f.read(), default_backend())
            info["expires"] = cert.not_valid_after_utc.strftime("%Y-%m-%d")
            info["subject"] = str(cert.subject)
        except Exception:
            info["expires"] = "unknown"
    else:
        info["cert_exists"] = False
    return jsonify(info)


@app.route("/api/system/ssl/generate", methods=["POST"])
@login_required
def ssl_generate():
    """生成自签名SSL证书"""
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.backends import default_backend

    cert_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "certs")
    os.makedirs(cert_dir, exist_ok=True)
    cert_path = os.path.join(cert_dir, "server.crt")
    key_path = os.path.join(cert_dir, "server.key")

    try:
        key = rsa.generate_private_key(
            public_exponent=65537, key_size=2048, backend=default_backend()
        )
        subject = issuer = x509.Name([
            x509.NameAttribute(NameOID.COUNTRY_NAME, "CN"),
            x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "Default"),
            x509.NameAttribute(NameOID.LOCALITY_NAME, "Default"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "FN Remote"),
            x509.NameAttribute(NameOID.COMMON_NAME, "NAS"),
        ])
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.utcnow())
            .not_valid_after(datetime.utcnow() + timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(key, hashes.SHA256(), default_backend())
        )
        with open(cert_path, "wb") as f: f.write(cert.public_bytes(encoding=serialization.Encoding.PEM))
        with open(key_path, "wb") as f: f.write(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
        return jsonify({
            "message": "自签名证书已生成",
            "cert": cert_path,
            "key": key_path,
        })
    except Exception as e:
        return jsonify({"error": f"生成失败: {str(e)}"}), 500
@app.route("/manifest.json")
def manifest():
    return jsonify({
        "name": "飞牛NAS 远程控制",
        "short_name": "NAS控制",
        "description": "远程管理飞牛NAS",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#0d1117",
        "theme_color": "#0d1117",
        "orientation": "portrait",
        "icons": [{
            "src": "/static/icon.svg",
            "sizes": "192x192",
            "type": "image/svg+xml"
        }]
    })


# ============================================================
# 启动
# ============================================================
if __name__ == "__main__":
    ssl_context = None
    scheme = "http"

    # SSL 自签名
    cert, key = CONFIG["SSL_CERT"], CONFIG["SSL_KEY"]
    if cert and key and os.path.exists(cert) and os.path.exists(key):
        ssl_context = (cert, key)
        scheme = "https"
    elif CONFIG["SSL_SELFSIGNED"]:
        cert_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "certs")
        cert_path = os.path.join(cert_dir, "server.crt")
        key_path = os.path.join(cert_dir, "server.key")
        if os.path.exists(cert_path) and os.path.exists(key_path):
            ssl_context = (cert_path, key_path)
            scheme = "https"
            print("[i] 使用自签名证书")

    print(f"""
╔══════════════════════════════════════════╗
║       飞牛NAS 远程控制 v1.2             ║
║                                          ║
║  内网地址: {CONFIG['NAS_ADDRESS']}:{CONFIG['PORT']}        ║
║  用户名:  {CONFIG['USERNAME']}                        ║
║  密码:    {CONFIG['PASSWORD']}                    ║
║                                          ║
║  ⚠ 请务必修改默认密码!                   ║
╚══════════════════════════════════════════╝
    """)
    app.run(
        host=CONFIG["HOST"],
        port=CONFIG["PORT"],
        debug=CONFIG["DEBUG"],
        ssl_context=ssl_context,
    )