# AI-Ops Pro — Web 客户端（PyWebView）

基于 **PyWebView + 本地 HTML/CSS/JS** 的桌面壳，逻辑在 Python（`AI_Ops_Web_Client.py`），与旧版 Tk 客户端（`AI_Ops_Client_v1.0.py`）可并存；本路线用于替代旧界面。

## 功能概览

- 授权码登录、环境预检（`.runtime`）、心跳与 Token 状态  
- 对话（`/v1/chat`）：按控端返回的 **`ok` / `content` / `toolCalls` / `tokenBalance`** 解析（与 Tk 一致，非 OpenAI `choices` 包）  
- **多会话**：侧边栏会话列表；每会话独立对话与运行日志；登录与集群配置全局共享  
- **上下文**：接近预算时自动摘要压缩旧轮次（见 `DEVELOPMENT_LOG.md` §2.4）  
- **集群**：添加/删除主机、连通性探测、控端资产同步  
- **MCP**：`test-servers`、`cluster-exec`（多机批量命令）  
- **SSH 实时**：单机流式输出、中断  
- **截图**：全屏抓取、预览  
- **图片分析**：`/v1/vision`  
- **窗口**：无边框 + 深色自定义标题栏（最小化 / 最大化 / 关闭；标题区可拖动，双击最大化）  
- **品牌**：界面使用 `webui/logo.png`；Windows 任务栏/窗口图标与 **打包后的 EXE 图标** 使用 `assets/app.ico`  

## 环境

- Windows 推荐；依赖见 `requirements.txt`（含 `pywebview`）。  
- 在 **`client_exe` 目录下** 安装与启动（路径与资源相对本目录）。

```powershell
cd E:\CodexAI\aiops\client_exe
pip install -r requirements.txt
python AI_Ops_Web_Client.py
```

调试（可选）：设置环境变量 `AIOPS_WEB_DEBUG=1` 后再启动，便于查看 WebView 调试信息。

## 打包 EXE（免安装）

使用 `AI_Ops_Web_v2.2.spec`（单文件 EXE，已配置图标与静态资源）：

```powershell
cd E:\CodexAI\aiops\client_exe
pyinstaller --noconfirm AI_Ops_Web_v2.2.spec
```

产物：`dist\AI_Ops_Web_v2.2.exe`（图标来自 `assets\app.ico`）。

发布建议：将 `dist` 下生成目录或单文件连同说明打包 zip，用户解压即用。

## 更换 Logo / EXE 图标

1. 替换 **`assets/logo.png`**（源图）。  
2. 重新生成 ICO（多尺寸，供 Windows 与 PyInstaller 使用）：

```powershell
cd E:\CodexAI\aiops\client_exe
python -c "from PIL import Image; im=Image.open('assets/logo.png').convert('RGBA'); im.save('assets/app.ico', format='ICO', sizes=[(256,256),(128,128),(64,64),(48,48),(32,32),(16,16)])"
```

3. 复制到前端目录（与页面引用一致）：

```powershell
Copy-Item -Force assets\logo.png webui\logo.png
```

4. 重新执行 `pyinstaller --noconfirm AI_Ops_Web_v2.2.spec`。

## 资源与入口

| 路径 | 说明 |
|------|------|
| `AI_Ops_Web_Client.py` | Web 壳入口 |
| `webui/` | 页面（`index.html`、`style.css`、`app.js`、`logo.png`） |
| `assets/app.ico` | 窗口/任务栏/EXE 图标 |
| `assets/logo.png` | 图标源图备份 |
| `AI_Ops_Web_v2.2.spec` | PyInstaller 配置 |

## 后续可迁移项（可选）

- SFTP 上传、MCP SSE 面板、对话附图拖放等与旧版 Tk 对齐的细节能力。
