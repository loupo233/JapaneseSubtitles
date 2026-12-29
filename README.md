# Windows 日中实时字幕

捕获 Windows 默认播放设备，使用本地 Whisper 识别日语。每句保留在列表中，右侧显示时间。时间按音频片段起点和识别片段偏移估算。同一识别片段内拆分的句子可能显示相同时间。

## 使用

Windows 程序包解压后运行 JapaneseSubtitles.exe，保留旁边的 _internal 文件夹。选择 CPU 或 NVIDIA CUDA、模型，点击开始。首次使用需要下载模型。

新版使用无控制台窗口模式。点击“查看日志”可打开本地诊断日志，文件位于 %LOCALAPPDATA%\JapaneseSubtitles\logs\app.log。日志可能包含运行环境信息，分享前请检查内容。

Windows 音频回环偶尔会报告数据不连续，可能漏掉部分声音。若频繁发生，请确认默认输出设备稳定，并尝试 CPU 或较小模型。PNG 色彩配置、未登录模型下载服务和缓存符号链接警告通常不会阻止运行。

勾选“允许联网翻译”后，默认翻译最新一句。点击历史句子可翻译该句并停留在历史模式。点击“跟随最新”恢复自动翻译。

## 翻译设置

- Google 使用无需密钥的非官方网页接口，可能受网络和频率限制影响。
- DeepL 需要 API 密钥，选择对应的 Free 或 Pro 套餐。
- Microsoft Azure 需要 Translator 资源密钥，按资源要求填写区域。
- 使用系统 VPN 时通常可将代理留空。若代理软件提供 HTTP 代理端口，可填写例如 http://127.0.0.1:7890。仅有 SOCKS 端口时请使用代理软件提供的 HTTP 端口。
- 识别出的日语文本会发送至所选服务。密钥仅保存在当前程序内存中，关闭程序后需重新填写。

## GPU

NVIDIA CUDA 需要兼容的 NVIDIA 驱动、CUDA 12、cuBLAS 和 cuDNN 9 运行库。参见 https://github.com/SYSTRAN/faster-whisper#gpu 。运行失败可切换 CPU。

## 源码运行

安装 64 位 Python 3.11，双击启动.bat。首次启动会安装依赖。程序不会自动保存录音或字幕。

## 构建 Windows 程序包

安装 Python 3.11 后，在项目目录执行以下命令。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller hf_xet
.\build.ps1
```

发布目录在 `dist/JapaneseSubtitles`。本仓库保存源码，模型和构建产物不纳入版本控制。
