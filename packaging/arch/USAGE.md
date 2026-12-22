# BgPicker for Umbriel：Arch 软件包

下载自己架构的 CI 产物，解压下载的 ZIP 后在同一目录运行 `sha256sum -c SHA256SUMS`，
确认 OK，再 `sudo pacman -U ./bgpicker-umbriel-*.pkg.tar.zst`。这是实验包，不在正式源，
没有仓库签名；校验和是文件完整性检查，不是软件包签名。不要关闭 pacman 的签名检查，
不要用 `--nodeps`。遇到签名策略或 ABI 不兼容就先停下，而不是强行替换系统包。

安装不会启动服务、改 Noctalia/Umbriel 或写入 HOME。软件包使用五个 `/usr/bin/bgpicker*`
原生程序及启动器 `/usr/bin/bgpicker`，不需要源码。旧手动安装在 `~/.local/bin`
中的同名链接可能排在 PATH 前面，可直接使用这里的绝对路径。关闭 Noctalia 自己的
壁纸功能后，在 Umbriel 中以普通用户运行：

```sh
mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/bgpicker"/{wallpapers,dynamic,layered}
bgpicker apply-static "/绝对路径/图片.jpg" --mode parallax
bgpicker video normal "/绝对路径/视频.mp4"
bgpicker toggle
bgpicker status --no-start
```

默认媒体目录分别为上述三个用户目录，也可用 `bgpicker config init` 创建用户配置，
在 `[paths]` 中指定自己的目录。安装不包含示例插画，分层场景由用户提供。
`/usr/share/doc/bgpicker-umbriel/examples/umbriel.toml` 仅供手动参考。卸载前先
`bgpicker stop`，再 `sudo pacman -R bgpicker-umbriel`；个人媒体和配置会保留。
不要对系统包运行源码仓库的 uninstall.sh。没有必要重启系统。

使用 Noctalia v5 时，保留 `[wallpaper] enabled = false`，如果希望随壁纸配色，请在
Noctalia 的主题设置中选择“壁纸”（`[theme] source = "wallpaper"`）。BgPicker
通过 Noctalia 官方外部壁纸 IPC 同步当前图片；视频使用一张稳定的代表帧，
分层使用预览或合成图，不让 Noctalia 重复绘制。不使用 Noctalia 或使用固定配色时
不改你的设置。更新包后运行 `bgpicker stop && bgpicker startup` 重启旧进程；
如果旧版提示守护进程未退出，先注销并重新登录 Umbriel，不要反复启动另一个实例。
`noctalia msg wallpaper-get` 显示当前取色图片，`noctalia msg color-scheme-get` 检查配色源。

FFmpeg 依赖校验解码库实际的 SONAME；当前 Erhai 的 ffmpeg-denial 提供 ffmpeg 及对应
libavcodec、libavformat、libavutil、libswscale。软件包不绑定某个驱动/解码后端。
如果 pacman 提议移除 ffmpeg-denial 或关键库 ABI 不匹配，请取消，检查包版本或重建。
ARM64 构建不证明 Iris 硬解、旋转/休眠或 120/144 Hz 性能均已通过实机验收。

从源码构建：切到源码仓库的 `packaging/arch` 目录，先安装 base-devel 和 PKGBUILD
列出的构建、测试依赖，再用普通用户运行 `makepkg -s`。不要用 root 运行 makepkg。
源码固定到不可变的提交，Cargo.lock 锁定依赖；先校验并缓存依赖，再离线编译和测试。
