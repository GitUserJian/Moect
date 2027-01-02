## Moect 2.2.1

### 群聊消息

- 修复部分引用回复只剩空白、合并转发点开后缺少明细的问题。对于不完整的消息，尽量保留仍可读取的正文和引用内容。
- 同步更新会话预览、导出和 MCP 检索。已经导出的 HTML 如需显示修复后的消息，请重新导出。

### 图片与增量导出

- 改进本地图片匹配，减少微信里能看到、导出后却空白的情况。任务详情中会分别列出缺失图片、缩略图和缓存图的数量。
- 暂时只有缩略图时，先保留能看到的图片。以后本地有了更清晰的文件，可以通过增量导出补齐，避免重复添加消息或用小图覆盖大图。
- Windows 版在符合条件的任务中，可以通过「匹配本地原图」补充图片，也可以在会话预览中为单张图片手动选择文件。

### 插件激活

- 修复部分电脑因本地证书链过期而无法激活、验证授权或下载插件的问题。遇到这类错误时，Moect 会换用独立证书库重新校验，仍会检查证书有效期和域名。
- 已激活的设备可以直接升级，无需提前解绑或清除缓存。

### 下载与升级

| 系统 | 安装包或便携版 |
| --- | --- |
| Windows x64 | 安装版 [Moect-2.2.1-Setup-x64.exe](https://github.com/mofan6/Moect/releases/download/v2.2.1/Moect-2.2.1-Setup-x64.exe) · 便携版 [Moect-2.2.1-Windows-x64.zip](https://github.com/mofan6/Moect/releases/download/v2.2.1/Moect-2.2.1-Windows-x64.zip) |
| Mac · Apple Silicon（M 系列） | [Moect-2.2.1-macOS-arm64.zip](https://github.com/mofan6/Moect/releases/download/v2.2.1/Moect-2.2.1-macOS-arm64.zip) |
| Mac · Intel | [Moect-2.2.1-macOS-x86_64.zip](https://github.com/mofan6/Moect/releases/download/v2.2.1/Moect-2.2.1-macOS-x86_64.zip) |
| Linux x86_64 | Debian / Ubuntu [Moect-2.2.1-Linux-amd64.deb](https://github.com/mofan6/Moect/releases/download/v2.2.1/Moect-2.2.1-Linux-amd64.deb) · 便携版 [Moect-2.2.1-Linux-x86_64.tar.gz](https://github.com/mofan6/Moect/releases/download/v2.2.1/Moect-2.2.1-Linux-x86_64.tar.gz) |

Mac 预览版需要 macOS 14 或更高版本。点苹果菜单里的「关于本机」查看芯片，下载对应版本，解压后把 `Moect.app` 拖到「应用程序」。两个版本均在 GitHub Actions 对应的 Mac 环境里用演示数据做过测试。应用使用临时签名，尚未经过 Apple 公证。

Mac 和 Linux 版需要打开本地已解密的电脑备份，不能直接连接正在运行的客户端。Mac 也支持未加密的 iPhone 访达备份。

三端源码包含群聊年报和插件管理功能。独立插件按需安装，安装包和源码均不附带这些插件包、模型或授权凭据。

[Windows 源码](https://github.com/mofan6/Moect/tree/v2.2.1) · [Mac 源码](https://github.com/mofan6/Moect/tree/0e6779625db301ab6e243c536b966c057091bf84) · [Linux 源码](https://github.com/mofan6/Moect/tree/a29e7bdf3d0ad25ae82b9554fd7f5087f88f0604) · [文件校验值](https://github.com/mofan6/Moect/releases/download/v2.2.1/SHA256SUMS.txt)
