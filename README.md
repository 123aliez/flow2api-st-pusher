# Flow2API ST Pusher

> 本机守护进程，定时从 Chrome 中提取 Google session token 并推送到远端 flow2api，不接入 Nginx，不暴露公网端口。

---

## 功能

- 通过 Chrome DevTools 连接本机 Chrome，提取 `__Secure-next-auth.session-token`
- 定时推送到远程 flow2api 的 `/api/plugin/update-token` 接口
- 支持自动自愈：遇到 401 时自动刷新页面 → 重启 Chrome → 再次重试
- 以 Systemd 服务运行，支持开机自启

---

## 依赖

- Python 3.11+
- Google Chrome
- Xvfb（虚拟显示）

---

## 安装

### 1. 克隆项目

```bash
git clone https://github.com/your-username/flow2api-st-pusher.git
cd flow2api-st-pusher
```

### 2. 安装 Python 依赖

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium
```

### 3. 配置

```bash
cp config.toml.example config.toml
# 编辑 config.toml，填入你的 flow2api_url 和 connection_token
```

### 4. 部署 Systemd 服务

详见 [DEPLOY.md](./DEPLOY.md)

---

## 使用

```bash
# 手动推送一次
.venv/bin/python pusher.py once

# 查看最近推送状态
.venv/bin/python pusher.py status

# 守护进程模式（由 systemd 管理）
.venv/bin/python pusher.py
```

---

## 日志关键字

| 关键字 | 含义 |
|--------|------|
| `SUCCESS token_updated` | 推送成功 |
| `SUCCESS token_updated_after_refresh` | 刷新页面后恢复成功 |
| `SUCCESS token_updated_after_chrome_restart` | 重启 Chrome 后恢复成功 |
| `ERROR session_token_missing` | Chrome 中未取到 session token |
| `ERROR upstream_session_unauthorized` | 上游拒绝 token，自动自愈未恢复 |
| `ERROR chrome_not_running` | Chrome 未启动或远程调试端口不可用 |

---

## 注意事项

- `config.toml` 包含敏感信息，已加入 `.gitignore`，**切勿提交**
- Chrome profile 目录保存了 Google 登录态，**切勿删除**
- 如需重新登录 Google，参考 DEPLOY.md 中的 SSH 隧道 + VNC 方案
