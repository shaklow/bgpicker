# BgPicker for Umbriel：Arch 软件包

已配置 [myarchrepo](https://github.com/shaklow/my-arch-repo) 的 Arch Linux / Arch Linux ARM
系统请使用 `sudo pacman -Syu myarchrepo/bgpicker-umbriel`。两个架构由仓库原有密钥签名，
R2 为主镜像，GitHub 为备用。安装不会自动启用该源。

CI 也提供测试构建；它们是未签名的输入，不是仓库发行包。需要单独检查时，下载自己架构的
ZIP，解压并运行 `sha256sum -c SHA256SUMS`。不要关闭 pacman 签名检查或使用 `--nodeps`；
签名、依赖或 ABI 不匹配时先取消安装。

安装不会启动服务、改 Noctalia/Umbriel 或写入 HOME。软件包使用五个 `/usr/bin/bgpicker*`
原生程序及启动器 `/usr/bin/bgpicker`，不需要源码。旧手动安装在 `~/.local/bin`
中的同名链接可能排在 PATH 前面，可直接使用这里的绝对路径。原生 BgPicker 渲染在
`bottom` 层（位于 Noctalia 默认 `background` 层壁纸之上），无需提前关闭 Noctalia
的壁纸服务；在 Umbriel 中以普通用户运行：

```sh
mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/bgpicker"/{wallpapers,dynamic,layered}
bgpicker apply-static "/绝对路径/图片.jpg" --mode parallax
bgpicker video normal "/绝对路径/视频.mp4"
bgpicker toggle
bgpicker status --no-start
```

默认媒体目录分别为上述三个用户目录，也可用 `bgpicker config init` 创建用户配置，
在 `[paths]` 中指定自己的目录。默认与自定义根目录都递归查找图片和视频；重新打开选择器即可刷新。同名文件按相对路径区分，分层场景可放在子分类中，但其图层不会拆成散图。安装不包含示例插画，分层场景由用户提供。
`/usr/share/doc/bgpicker-umbriel/examples/umbriel.toml` 仅供手动参考。卸载前先
`bgpicker stop`，再 `sudo pacman -R bgpicker-umbriel`；个人媒体和配置会保留。
不要对系统包运行源码仓库的 uninstall.sh。没有必要重启系统。

使用 Noctalia v5 时，原生模式无需关闭 `[wallpaper] enabled`（只有切到 `simple` /
`swaybg` 模式时才需设 `enabled = false`）。如果希望随壁纸配色，请在 Noctalia 的主题
设置中选择“壁纸”（`[theme] source = "wallpaper"`）。BgPicker 通过 Noctalia 官方外部
壁纸 IPC 同步当前图片；视频使用一张稳定的代表帧，分层使用预览或合成图。不使用 Noctalia
或使用固定配色时不改你的设置。更新包后运行 `bgpicker stop && bgpicker startup` 重启
旧进程；如果旧版提示守护进程未退出，先注销并重新登录 Umbriel，不要反复启动另一个实例。
`noctalia msg wallpaper-get` 显示当前取色图片，`noctalia msg color-scheme-get` 检查配色源。


**锁屏跟随（独立于面板取色）：**选一次壁纸，再运行 `bgpicker lockscreen-path`。在 Noctalia 的设置 → 锁屏 → 自定义壁纸中选择打印的绝对路径；原生模式无需关闭桌面壁纸服务。默认文件是 `${XDG_STATE_HOME:-~/.local/state}/bgpicker/lockscreen/current.png`。静态图片保留原分辨率，视频取稳定代表帧，分层取预览或合成图；在切换和恢复时原子更新。固定主题也可用。不会修改既有锁屏、认证、模糊或转场选项；主动启用的 Noctalia 桌面截图背景优先。下次锁屏读取新图，不在已锁定时强制刷新。可用 `BGPICKER_LOCKSCREEN_SYNC=0` 单独停用或设置 `BGPICKER_LOCKSCREEN_DIR` 为自己的绝对专用目录。

FFmpeg 依赖校验解码库实际的 SONAME；当前 Erhai 的 ffmpeg-denial 提供 ffmpeg 及对应
libavcodec、libavformat、libavutil、libswscale。软件包不绑定某个驱动/解码后端。
如果 pacman 提议移除 ffmpeg-denial 或关键库 ABI 不匹配，请取消，检查包版本或重建。
ARM64 构建不证明 Iris 硬解、旋转/休眠或 120/144 Hz 性能均已通过实机验收。

从源码构建：切到源码仓库的 `packaging/arch` 目录，先安装 base-devel 和 PKGBUILD
列出的构建、测试依赖，再用普通用户运行 `makepkg -s`。不要用 root 运行 makepkg。
源码固定到不可变的提交，Cargo.lock 锁定依赖；先校验并缓存依赖，再离线编译和测试。

### Immediate handoff to the signed software feed

After both native packages pass installation tests and an actual rolling release is published, CI requests the dedicated [BgPicker importer](https://github.com/shaklow/my-arch-repo/actions/workflows/bgpicker-import.yml). The central repository independently validates the source, both tested packages, and signed database before it signs anything. A fork, PR, obsolete commit, draft, failed build, or same-SHA rerun does not send a new notice. The six-hour central poll remains active, including if a notification fails.

One-time setup for the maintainer: create a fine-grained GitHub token limited to the target repository **shaklow/my-arch-repo**, with **Actions: read and write** (automatic metadata read only; do not add contents-write, workflows-write or administration). Save it directly in **shaklow/bgpicker → Settings → Secrets and variables → Actions** as `BGPICKER_FEED_DISPATCH_TOKEN`. Choose an expiry and rotate it before that date. The token is used only in a checkout-free handoff job. GitHub's Actions permission is repository-wide rather than specific to a single workflow; this job invokes only the dedicated importer. Do not put the token in a commit, issue or chat. No pacman signing keys or R2 credentials belong in this repository.
