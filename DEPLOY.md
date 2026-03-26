# Flow2API ST Pusher 部署指南

在本机通过 Xvfb + Chrome 定时提取 Google Labs Session Token，并推送到远程 flow2api。

## 当前实际部署

- 项目目录：`/root/flow2api-st-pusher`
- 主程序：`/root/flow2api-st-pusher/pusher.py`
- 配置文件：`/root/flow2api-st-pusher/config.toml`
- Python 虚拟环境：`/root/flow2api-st-pusher/.venv`
- 状态文件：`/root/flow2api-st-pusher/status.json`
- Chrome profile：`/var/lib/flow2api-st-pusher/chrome-profile`
- Xvfb 服务：`flow2api-st-pusher-xvfb.service`
- Pusher 服务：`flow2api-st-pusher.service`
- Chrome 远程调试端口：`9223`
- Xvfb Display：`:103`

## 工作原理

1. `flow2api-st-pusher.service` 定时运行 `pusher.py`
2. 脚本通过 Chrome DevTools 连接到本机 Chrome
3. 从 Chrome cookie 中提取 `__Secure-next-auth.session-token`
4. 调用远端 `flow2api` 的 `/api/plugin/update-token` 推送 token

## 自动自愈逻辑（2026-03-12）

如果远端返回 `401`，说明当前抓到的 Google session token 被上游拒绝。脚本会自动按以下顺序恢复：

1. 刷新 Flow 页面，重新抓 token，再推一次
2. 如果还失败，自动重启 Chrome
3. 等 Chrome 启动并恢复 profile 后，再抓一次 token 再推一次

因此短暂 session 异常通常会自动恢复；只有 Google 登录态彻底失效时，才需要人工重新登录。

## config.toml 示例

```toml
# 远程 flow2api 地址和连接 Token
flow2api_url = "https://flow.hybaliez.com"
connection_token = "你的连接Token"

# Chrome 配置
chrome_binary = "/usr/bin/google-chrome"
chrome_port = 9223
chrome_profile_dir = "/var/lib/flow2api-st-pusher/chrome-profile"
display = ":103"
start_url = "https://labs.google/fx/vi/tools/flow"
log_file = "/var/log/flow2api-st-pusher-chrome.log"

# 刷新间隔（分钟）
refresh_interval_minutes = 30
```

## 首次登录 Google

首次部署后，需要人工登录一次 Google，Chrome profile 才会保存登录态。

可通过 SSH 隧道 + x11vnc 临时接入虚拟显示：

```bash
apt install -y x11vnc
x11vnc -display :103 -forever -nopw -listen 0.0.0.0 -rfbport 5900 &
```

登录完成后关闭 `x11vnc` 即可。之后 `chrome-profile` 会持久化保存登录态。

## 常用命令

```bash
# 查看服务状态
systemctl status flow2api-st-pusher.service
systemctl status flow2api-st-pusher-xvfb.service

# 查看日志
journalctl -u flow2api-st-pusher.service -f

# 手动推送一次
/root/flow2api-st-pusher/.venv/bin/python /root/flow2api-st-pusher/pusher.py once

# 查看最近一次推送状态
/root/flow2api-st-pusher/.venv/bin/python /root/flow2api-st-pusher/pusher.py status
```

## 常见日志关键字

- `SUCCESS token_updated`：本次推送成功
- `SUCCESS token_updated_after_refresh`：刷新 Flow 页面后恢复成功
- `SUCCESS token_updated_after_chrome_restart`：重启 Chrome 后恢复成功
- `ERROR session_token_missing`：Chrome 中未取到 session token
- `ERROR upstream_session_unauthorized`：上游拒绝 token，且自动自愈未恢复
- `ERROR chrome_not_running`：Chrome 没启动或远程调试端口不可用

## 排查结论（2026-03-12）

已确认：之前不是“没有自动推送”，而是定时任务一直在执行，但远端一段时间持续返回：

- `Flow API request failed: HTTP Error 401`

这说明当时抓到的 Google session token 被上游拒绝，不是服务未部署。当前服务、Chrome profile、手动推送均已验证正常。