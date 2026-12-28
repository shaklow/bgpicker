# BgPicker for Umbriel · Linux / ARM64

`umbriel-arm64` 是基于上游 Rust 实现的 **Umbriel 专用实验分支**，不改变原 `rust` 分支。每个输出只创建一个桌面背景，支持静态、视频、分层、视差、GPU 换图动画及按需启动的原生选择器。概览的模糊和工作区缩略图由 Umbriel 自己合成，不叠加一个全屏模糊层。无需 FEX、niri、Quickshell 或改过的 swaybg。

## Pacman 安装包（推荐）

签名索引中已有此包时，已配置 [myarchrepo](https://github.com/shaklow/my-arch-repo) 的系统使用 `sudo pacman -Syu myarchrepo/bgpicker-umbriel` 安装双架构签名包。想单独测试构建产物，可在 [Arch 包构建](https://github.com/shaklow/bgpicker/actions/workflows/arch-package.yml?query=branch%3Aumbriel-arm64) 中下载最近成功运行的 `aarch64-pacman`（Erhai）或 `x86_64-pacman` 产物。解压 ZIP，先 `sha256sum -c SHA256SUMS`，再 `sudo pacman -U ./bgpicker-umbriel-*.pkg.tar.zst`。无需克隆源码、使用 FEX 或运行 `deploy.sh`。CI ZIP 是未签名的构建输入，不等同于正式源的签名包。两种方式都不会替你启用软件源或替换 Denial FFmpeg。安装后用 `bgpicker` 代替下文的 `./bgpicker.sh`，个人媒体放在 `${XDG_DATA_HOME:-~/.local/share}/bgpicker/{wallpapers,dynamic,layered}`。详见 [安装、依赖和卸载](packaging/arch/USAGE.md) 与 [PKGBUILD](packaging/arch/PKGBUILD)。

选择器内，触控板双指横滑时卡片跟着手指移动：不抬指就能连续浏览多张，也能反向拖回。抬指吸附到当前高亮卡片，不会惯性多跳或直接应用；按 Enter 或点击卡片才确认。默认保持直线列表，双指拖到两端会停住；滑动不会改变排列方式。双指竖滑或鼠标滚轮仍切换静态、视频、分层分类；一次双指手势只锁定一个方向。

想让首尾卡片相邻排列，在 `~/.config/bgpicker/config.toml` 已有的 `[picker]` 下添加 `circular_layout = true`（默认 `false`）。这需要 `carousel_mode = "wrap"`；`"standard"` 始终显示有界列表。开启后，鼠标、键盘和触控板从打开选择器起就共用环形排列；关闭时保留原有鼠标和键盘的端点导航。编辑这两项会刷新打开的菜单，不会改动已应用的壁纸。

触屏无需额外配置。选择器直接读取 Wayland 的单指触摸：左右拖动浏览当前分类，向上滑到下一类、向下滑到上一类；松手只吸附到高亮卡片，轻点卡片才应用。横滑同样遵循上述直线/环形布局。多指、长按和系统取消的触点不会被当成点按；合成器保留的系统边缘手势不由选择器接管。

### 自动滚动版本和手动打包

`umbriel-arm64` 每次推送都会按当前**准确提交**打包，不需要再改配方或提交版本号。以已发布的 `0.1.0.umbriel1-3` 为基准，此后每个第一父提交依次为 `-3.1`、`-3.2` 等；一次推送多个提交时只构建此次推送的分支头，所以可有跳号。相同 SHA 重跑不会重发版本或覆盖已发布文件。历史改写引起版本冲突时会停止；不要强推这个分支的发布历史。

每次先验证归档的 Git 提交和 SHA-256，再用同一配方在两个原生架构上运行 `makepkg`、安装、通过用户入口测试并卸载。全部通过才创建不可变的预发布输入，包含 `source.json` 和对应 `PKGBUILD`；流程不向源码分支回写。软件源是独立的签名/同步步骤，配置就绪后每 6 小时检查输入。在 `myarchrepo` 实际索引看到版本后才能从该源更新。预发布本身不是仓库签名包。

手动从某个完整 Git checkout 生成同一份滚动配方（无 sudo）：

```sh
git switch umbriel-arm64
python3 packaging/arch/rolling.py plan
python3 packaging/arch/rolling.py recipe --out "$HOME/bgpicker-build-$(git rev-parse --short HEAD)"
cd "$HOME/bgpicker-build-$(git rev-parse --short HEAD)"
makepkg -s
```

在切换目录前先计算输出路径也可以。浅克隆请先 `git fetch --unshallow`。直接到 `packaging/arch` 运行 `makepkg -s` 则是保留的固定 `-3` 配方，不会假装在构建当前提交。

## 从源码安装（Arch Linux / Arch Linux ARM）

在已经能正常运行 Umbriel 的机器上，用普通用户操作，不要用 sudo 运行安装脚本：

```sh
git clone --branch umbriel-arm64 --single-branch https://github.com/shaklow/bgpicker.git
cd bgpicker
# 构建器、FFmpeg/DRM/Wayland、EGL/GLES（保留系统中与设备匹配的实现）
sudo pacman -S --needed rust gcc pkgconf libdrm wayland libxkbcommon libglvnd
# 确认现有 FFmpeg（含派生包）提供开发库，尤其不要为了安装工具把 Erhai 的定制包换掉
pkg-config --modversion libavcodec libavformat libavutil libswscale
# 如未安装以上库，使用本发行版与驱动配套的 FFmpeg。
# 缩略图、海报提取、字体；只有 simple 模式需要 swaybg
sudo pacman -S --needed imagemagick noto-fonts-cjk python util-linux swaybg
./deploy.sh --check-only
./deploy.sh
```

脚本以本机架构构建锁定的 Cargo 工作区，将五个程序链接至 `~/.local/bin`，不覆盖已有程序，不自动开始绘制，也不修改任何桌面配置。已有 FFmpeg CLI 用于视频缩略图，`magick` 用于壁纸缓存；实际视频由 FFmpeg 库解码。可用 `cargo build --locked --release --workspace` 手动编译。建议使用当前稳定 Rust。

## 首次运行

1. 原生 BgPicker（静态、视频、分层）渲染在 Wayland `bottom` 层，位于 Noctalia 默认 `background` 层壁纸之上、普通窗口之下，因此**不再需要先关闭** Noctalia 的壁纸服务（`[wallpaper] enabled` 保持默认 `true` 即可正常显示）。只有切到 `./bgpicker.sh engine simple`（原版 `swaybg`，固定在 `background` 层）时，才需要在 **设置 → 壁纸 → 常规**关闭“启用”（`[wallpaper] enabled = false`），否则两个背景会相互遮盖。[Noctalia 官方说明](https://docs.noctalia.dev/noctalia/v5.8.0/getting-started/faq/)
   如果要让面板、通知等**继续跟壁纸取色**，在 Noctalia 的主题设置中选“壁纸”（`[theme] source = "wallpaper"`）。原生模式下即使 `[wallpaper] enabled = true`，BgPicker 也会通过官方 `noctalia msg wallpaper-set` 提供取色素材：图片用原图，视频只生成一次代表帧，分层场景用场景预览或各层的合成图；启动恢复时也会同步。它不会替你开启主题、切走固定配色或改配置。升级后可用 `bgpicker stop && bgpicker startup` 重启旧守护进程，不必重启系统。若旧版进程未退出，不要再启动一个，注销并重新登录 Umbriel 即可。在要诊断的会话中用 `noctalia msg wallpaper-get` 查看实际取色路径，用 `noctalia msg color-scheme-get` 查看活动配色。将 `BGPICKER_NOCTALIA_SYNC=0` 传给 BgPicker 会关闭联动，见下节的独立锁屏开关。
2. 将图片放入 `wallpapers/`，视频放入 `dynamic/`（也可以用绝对路径）。在 **Umbriel 会话**中试：
   ```sh
   ./bgpicker.sh apply-static "/绝对路径/图片.jpg" --mode parallax
   ./bgpicker.sh transition wave
   ./bgpicker.sh video normal "/绝对路径/视频.mp4"
   ./bgpicker.sh toggle             # 原生选择器；再按关闭
   ./bgpicker.sh status --no-start # 不为状态查看而启动守护进程
   ```
   `umbriel_connected: true`，并且 `outputs` 有自己的输出，才说明连接到了合成器。JSON 状态用 `./bgpicker.sh status --no-start --json`（字段 `umbrielConnected`）。不用视频时切回 `./bgpicker.sh engine full`；可单独试简洁模式 `./bgpicker.sh engine simple`（单个原版 swaybg，不会修改二进制）。分层素材用 `./bgpicker.sh engine layered ./layered/pastel-girls`。
3. 需要开机恢复或快捷键，再手动合并 [Umbriel TOML 示例](examples/umbriel.toml) 中的键。在已有 `[general].autostart` 列表中**追加** `"bgpickerctl startup"`，不要覆盖已有的 `noctalia` 等条目。若 `~/.local/bin` 不在会话 PATH 中，改用绝对路径。加键前检查有无冲突，然后 `umbriel config validate`。自启动从下次登录起生效。`./deploy.sh --start` 是一次性的显式启动，不会写自启动。
4. 退出用 `./bgpicker.sh stop`；撤销时删掉自己加的启动项即可。`./uninstall.sh` 只移除本 checkout 的链接；`--purge-data` 显式清除 BgPicker 的设置、缓存和状态，不删源码或个人媒体。

## 锁屏壁纸跟随（Noctalia v5）

桌面由 BgPicker 在 `bottom` 层渲染，无需关闭 Noctalia 的 `[wallpaper] enabled`（`simple` 模式除外）。在已经安装 Noctalia 的会话里，更新后先运行 `bgpicker stop && bgpicker startup`，再选一次壁纸。运行 `bgpicker lockscreen-path`（源码版 `./bgpicker.sh lockscreen-path`）可打印这张**专属、持久**的 PNG 的准确绝对路径；查询本身不启动服务、不创建文件。一般是 `~/.local/state/bgpicker/lockscreen/current.png`。

**只需设置一次：**在 [Noctalia 设置 → 锁屏 → 自定义壁纸](https://docs.noctalia.dev/noctalia/v5.8.0/lockscreen/) 选择该 PNG，也可以自己将命令输出的**绝对路径**填入现有 `[lockscreen].wallpaper`。原来的自定义壁纸不会被替换或删除，BgPicker 不修改任何 Noctalia 配置。想恢复就把这一项改回以前的路径。若你已主动使用 Noctalia 的“模糊桌面截图”背景，该模式优先于自定义壁纸；此功能不会改变它、认证、模糊强度或转场设置。

静态图片保留原图像素与分辨率（动画图片取首帧）；视频为稳定代表帧，分层场景优先用作者预览、否则合成所有图层，生成的代表图最长边 2560 像素且不放大小图。切换和会话恢复时异步原子更新，不截屏、不逐帧写入。固定面板配色也可使用；锁屏图与取色文件不是同一路径。已锁定的画面不会被强制重绘，正常解锁并结束锁屏组件编辑器后，**下次锁屏**重新读取新图。

`BGPICKER_LOCKSCREEN_SYNC=0` 仅停止生成锁屏图，最后一张会保留；`BGPICKER_NOCTALIA_SYNC=0` 保留旧行为，默认停用两者；需要仅保留本地锁屏图时同时指定 `BGPICKER_LOCKSCREEN_SYNC=1`。没有安装 Noctalia 时默认不生成，可用 `BGPICKER_LOCKSCREEN_SYNC=1` 显式启用。可在启动 BgPicker 前将 `BGPICKER_LOCKSCREEN_DIR` 设为绝对的专用私有目录（新的目录，或权限 0700 的空目录）；输出始终是其中的 `current.png`。不要指定照片目录或已有自定义图片。查询路径和启动守护进程应使用相同的环境。多个独立会话若需要不同的锁屏图，可各用一个专用目录。BgPicker 自身不向登录界面或其他用户同步。

## 自定义目录与子目录

在 `~/.config/bgpicker/config.toml` 的 `[paths]` 中设置 `wallpapers_dir`、`videos_dir`、`layered_dir` 即可。图片和视频会递归查找：例如 `风景/海边/晨光.png`、`收藏/晨光.png` 在选择器中按相对路径区分，缩略图也不会串图。视频的“下一个”和启动时的自动选片使用同一目录顺序。分层目录也可以有分类，例如 `角色/场景A/{01-背景.png,02-人物.png}` 只显示为一个场景；即使媒体根重叠，也不会散列该场景中的各层。

新增、移走或重命名文件后重新打开选择器即可刷新，不必重启，也不会每帧扫描。用 `bgpicker catalog` / `bgpicker layered-catalog` 可检查实际目录。隐藏项、无法读取的子目录、失效链接以及根目录内的目录软链接都跳过；可将配置的根目录本身设为软链接。安装不会写入或移动壁纸。

## 视差、概览与视频的边界

- [Umbriel IPC](https://docs.noctalia.dev/umbriel/ipc/)：从 `$UMBRIEL_SOCKET` 或 `$XDG_RUNTIME_DIR/umbriel-$WAYLAND_DISPLAY.sock` 订阅 `windows/workspaces/outputs/overview`。使用字符串 ID、每屏活动工作区、工作区本地焦点和原生 `column`；同列的标签只计一次。老版本缺少列号时才按平铺窗口的目标 `x` 推断。焦点进入浮动窗口时保留上一平铺列；非滚动布局或无有效数据时居中。IPC 重新建立时替换旧状态。这是焦点驱动的平滑过渡，不是对触摸滚动逐帧跟手的保证。
- [Umbriel 工作区概览](https://github.com/noctalia-dev/umbriel/blob/6290de3d7139ea18f082d043b81ceafe4a7bfc0d/docs/user/workspaces-overview.md)：通过 `[overview].background_blur`、`workspace_wallpaper` 控制合成器效果。旧版独立 backdrop 的 CLI/状态仅为兼容保留，不能独立控制 Umbriel 缩略图或模糊强度。
- ARM64 是本地 CPU 架构，不代表设备拥有特定解码接口。默认 `[video].hw_accel = "auto"`：有 FFmpeg 可用的 VA-API 时尝试硬解，没有则可回落软件解码。Erhai 可在确认自己的 Iris VA-API 后端与目标编码兼容后使用；`BGPICKER_VAAPI_DEVICE=/dev/dri/renderD…` 可在**启动守护进程前**指定实际渲染节点。强制 `vaapi` 与 `software` 用于对照；强制 VA-API 不等于可回退。daemon 日志中的 `video decoder:` 显示解码器实际选择。当前渲染通路是 FFmpeg 硬解/软解后经 CPU 可见像素上传 GLES，不宣称 VA-API 零拷贝或直接对接 Denial 的 V4L2 M2M。建议先用 1080p/30 H.264 验证；144 Hz 桌面不要求视频以 144 fps 解码。
- 原动画与渲染器沿用上游。ARM64 编译或 QEMU 测试不等于在 OPD2413 的硬解、旋转、休眠唤醒、多屏或 120/144 Hz 帧率验收。请对照下列检查，勿将 CI 的软件渲染当作平板上的性能结果。

## 验证

```sh
cargo test --locked --workspace -- --test-threads=1
python3 -m unittest discover -s tests
```

[CI](https://github.com/shaklow/bgpicker/actions/workflows/umbriel.yml?query=branch%3Aumbriel-arm64) 在 Linux amd64 和原生 arm64 runner 上构建与测试。合成器集成脚本 `bash tests/umbriel-smoke.sh` 使用临时 HOME 和独立 headless 输出，对真正的 Umbriel 启动守护进程、状态、换图、视频、选择器、概览和退出做检查，不会在日常会话里替换壁纸。测试需完整的 Wayland/EGL 软件栈、FFmpeg、ImageMagick、中文字体；未连接 GPU 则不能据此判定 Iris 是否启用。

配置参考 [config.example.toml](config.example.toml)，`legacy/` 与 `UPDATES.md` 是 fork 前的历史材料，不是这个分支的安装指南。
