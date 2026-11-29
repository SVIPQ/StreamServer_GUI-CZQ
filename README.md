# 4K 60fps 超低延迟流媒体控制台

基于 Python GUI + JSON 配置文件驱动开源流媒体引擎（MediaMTX）的桌面控制台，支持 **RTMP / Enhanced RTMP、SRT、RTSP、WebRTC** 多协议转发，支持 **H.264 / H.265 (HEVC) / AV1** 视频编码与音频直通，最高支持 **4K 60fps**，目标延迟可控制在 **200ms 以内**，并支持多路流通道切换、局域网/公网/域名地址生成与 GitHub Actions 自动打包 Windows 可执行程序。

## 功能特性

* **多协议与高规格支持**：支持 RTMP、SRT、RTSP、WebRTC，兼容 H.264、H.265 (HEVC)、AV1 音视频流直通（Passthrough），上限支持 `3840x2160 (4K)` @ `60fps`。
* **超低延迟调优**：可设置目标延迟（`30ms ~ 200ms`），自动同步生成 SRT 延迟参数与缓冲队列配置，适合局域网实时采集、制作与转推。
* **多路流通道管理**：支持同时维护多条流路径（如 `live/stream1`、`live/stream2`、`live/stream3`），随时新增、删除或切换当前通道，一键刷新并复制对应的推流与拉流地址。
* **局域网与公网地址模式**：支持本机局域网 IP、自动查询/填写公网 IP，以及自定义域名或端口映射地址。
* **配置持久化与自动启动**：自动生成并读写 `server_config.json` 与底层引擎配置文件，支持软件启动时自动开启服务。
* **Windows 打包与云端构建**：内置打包路径适配与窗口图标加载逻辑，支持本地 PyInstaller 打包及 GitHub Actions 自动构建 Windows `.exe` 压缩包。

## 目录结构

```text
StreamServer_GUI/
├── .github/
│   └── workflows/
│       └── build-windows.yml   # GitHub Actions 自动打包工作流
├── main.py                     # Python GUI 主程序
├── app.ico                     # 应用图标（可选）
├── server_config.json          # 运行后自动生成的 JSON 配置文件
├── mediamtx.yml                # 运行后自动生成的流媒体引擎配置
└── mediamtx.exe                # 底层流媒体引擎可执行文件（需放置于同级目录）