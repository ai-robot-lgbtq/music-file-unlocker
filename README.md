# 音频转换器

Windows x64 本地工具。打开 NCMConverter.exe，添加或拖入不同平台的音乐下载文件，再点击单行「转换」或右下角的「转换所选」。可以在底部设置统一输出目录。

音频按照提取结果保存为 FLAC、MP3、OGG、Opus、M4A、MP4、WAV 或 WMA，保持原始编码。默认写入各自的源文件夹。遇到同名文件会加序号，源文件和已有输出都会保留。

转换会保留音频已有标签和封面，将完整的 NCM 元数据写入 NCM_METADATA 自定义标签。同名 .lrc 会随输出保留。FLAC、MP3、Ogg 和 MP4 系列还会将可解码歌词及其中可识别的词曲署名补入缺失标签。平台只存在于客户端数据库或服务器上的信息需要另行导出。

## 支持的下载格式

| 平台 | 支持的扩展名 |
| --- | --- |
| 网易云音乐 | `.ncm` |
| QQ 音乐 | `.qmc0`、`.qmc2`、`.qmc3`、`.qmc4`、`.qmc6`、`.qmc8`、`.qmcflac`、`.qmcogg`、`.tkm`、`.mmp4`、`.mflac`、`.mgg` 及两者带 `0`、`1`、`a`、`h`、`l`、`m` 的变体 |
| 酷狗音乐 | `.kgm`、`.kgma`、`.vpr`、`.kgm.flac`、`.vpr.flac` 的兼容 V3 文件 |
| 酷我音乐 | `.kwm` 的兼容文件 |

新版 QQ 音乐的 MusicEx 或 STag 文件使用文件外部的客户端密钥。酷狗 `.kgg` 需要客户端数据库。这些变体暂未接入。还可在 [Unlock Music 网页版的格式清单](https://github.com/inkpixe1/unlock-music#readme) 中看到虾米 `.xm`、JOOX `.ofl_en`、咪咕 `.mg3d` 及喜马拉雅 `.x2m`、`.x3m` 等格式。

## 从源码构建

需要 Windows x64、Python 3.12、Go 1.26.11 或更高版本和 PowerShell。Go 启用了自动工具链选择时，可由已安装的 Go 下载所需版本。构建时会从 PyPI、GitHub 和所配置的 Go 模块代理获取依赖，并校验 `ncmdump` 压缩包及 Unlock Music 模块的固定校验和。

```powershell
.\build.ps1
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

运行 `dist/MultiFormat/NCMConverter/NCMConverter.exe`，或解压 `dist/NCMConverter-MultiFormat-Windows-x64.zip` 后运行。移动程序时请保留同级的 `_internal` 目录。运行便携包无需安装 Python 或 Go。

## 隐私与文件处理

- 程序在本机读取你添加的音频和同名 `.lrc`。界面无需登录，转换流程未启用在线元数据查询。构建时的依赖下载需要联网。
- 转换会在输出目录中临时写入数据，完成后才以标准音频文件名发布结果。默认保留源文件，已有同名输出会加序号。
- 输出会保留歌曲标签、歌词、封面和 NCM 容器中的原始元数据。分享输出前，请检查文件名、标签、封面及同名歌词文件里是否含有不想公开的信息。
- 仓库中的测试使用程序生成的音频。提交问题时请使用合成样本和去除本机路径的错误信息。安全问题见 [SECURITY.md](SECURITY.md)。

## 第三方组件

- [taurusxin/ncmdump 1.5.1](https://github.com/taurusxin/ncmdump/tree/1.5.1)，MIT，作为单独的可执行程序调用。它的 Windows 构建使用 [TagLib](https://taglib.org/)。
- [Unlock Music CLI v0.2.12](https://pkg.go.dev/unlock-music.dev/cli@v0.2.12)，MIT，作为单独的可执行程序调用，用于 QQ 音乐、酷狗和酷我。许可文本与 Go 模块版本随包提供。
- [Qt for Python / PySide6 Essentials 6.12.0](https://github.com/pyside/pyside-setup)，窗口和控件，随包提供动态库和 Wheel 中的许可文本。
- [Lucide Static 0.468.0](https://github.com/lucide-icons/lucide/tree/0.468.0)，界面图标，随包提供许可文本。
- [PyInstaller 6.22.3](https://github.com/pyinstaller/pyinstaller)，Windows 打包工具。
- [Mutagen 1.47.0](https://github.com/quodlibet/mutagen/tree/release-1.47.0)，GPL-2.0-or-later，用于保存标准音频标签。
- [PyCryptodome 3.23.0](https://github.com/Legrandin/pycryptodome/tree/v3.23.0)，用于读取 NCM 元数据区。
