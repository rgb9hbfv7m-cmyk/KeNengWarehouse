# 科能仓库管理系统 V3.0

本版在 V2.9 基础上新增持续有效的局域网 HTTPS 证书、iPhone 信任配置引导和 iOS 扫码兼容回退。

## 1. 本版更新

- 手机网页标题统一为 **科能仓库管理系统**。
- 移除扫码页顶部的版本号、识别引擎/联网说明副标题和底部技术提示。
- 隐藏摄像头分辨率、FPS、Worker、ZXing-C++ 等仅供排障使用的技术信息；扫码操作区只保留普通操作提示。
- 电脑桌面窗口标题和主标题同步使用“科能仓库管理系统”。
- 新增 Windows 图形启动器：自动启动手机网页服务、显示手机访问地址、复制地址、在电脑浏览器打开网页，也可以打开电脑桌面管理界面。
- 增加 PyInstaller Windows onedir 打包脚本，将 Python 运行时及 Flask、Pillow、ZXing-C++、OpenPyXL、Cryptography 等依赖封装到发行目录。
- 冻结版的页面模板/静态资源从程序包内读取；库存数据库和日志保存在 EXE 同级目录，便于长期保存和备份。

## 2. 推荐使用：Windows 免依赖便携版

### 由软件发布者构建一次

1. 在 Windows 10/11 64 位电脑上准备 Python 3.10–3.13。此环境只用于构建，最终用户不需要安装 Python。
2. 将项目解压到英文路径，例如 `D:\KeNengWarehouseV30`，避免中文路径影响构建工具。
3. 双击 `build_windows_release.bat`。脚本使用项目根目录的 `warehouse_build.spec`，首次构建会建立独立 `.build_venv` 并下载 Python 依赖及打包工具。
4. 构建成功后生成：
   - `release\KeNengWarehouse_Portable\KeNengWarehouse.exe`
   - `release\KeNengWarehouse_Portable\_internal\`（Python 运行时、第三方库、网页模板和静态资源）
   - `release\KeNengWarehouse_Windows_Portable_V3.0.zip`
5. 将 ZIP 发送给其他用户。

最终便携包采用 PyInstaller **onedir** 形式，EXE 必须与同级 `_internal` 文件夹一起交付；不要只复制 EXE。Python 解释器和第三方依赖、网页模板及静态资源放在 `_internal` 目录中。最终用户无需安装 Python、pip、Flask、Pillow、ZXing-C++ 或 OpenPyXL；整个文件夹解压后双击 EXE 即可运行。

> 说明：当前制作环境为 Linux，无法在这里直接生成可在 Windows 上运行的 EXE。因此本次交付的是完整源码、启动器和 Windows 一键构建脚本；需要在 Windows 构建电脑执行一次构建脚本，才能生成最终免依赖 ZIP。

### 最终用户如何使用

1. 解压 `科能仓库管理系统_Windows免依赖版.zip` 到本地文件夹。
2. 双击 `KeNengWarehouse.exe`。
3. 启动器自动启动 HTTPS 手机服务，并显示手机访问地址。
4. 手机与电脑连接同一可信任 Wi-Fi/局域网。安卓可按浏览器提示处理证书；iPhone 首次先访问启动器显示的 HTTP 证书设置地址，安装 `.mobileconfig` 后，在「设置 > 通用 > 关于本机 > 证书信任设置」开启根证书完全信任，再访问 HTTPS 地址并允许摄像头。
5. 需要电脑本地操作时，点击启动器中的“打开电脑桌面版”。

Windows 防火墙首次可能询问网络权限，请仅允许专用网络。HTTPS 业务端口为 5000–5010，HTTP 证书下载端口为 5100–5110。不要将任何服务映射到公网。

## 3. 数据库与迁移

- 数据库固定保存在 EXE 同级目录 `data\warehouse.db`。
- 日志保存在 EXE 同级目录 `logs\server.log`。
- 其他电脑第一次运行时会自动创建空数据库。
- 若需要迁移现有库存和手机证书信任身份，先关闭程序，将原项目的整个 `data` 文件夹复制到便携包同级目录。
- 更新程序时先备份整个 `data` 文件夹，退出程序，再将该文件夹复制到新版本同级目录。`data\tls` 内的 CA 身份文件必须保留，否则手机需要重新安装新根证书。
- 不要让多台电脑通过网络共享盘同时读写同一个 SQLite 数据库。

## 4. 源码模式运行（开发/维护用）

源码模式需要 Windows Python 3.10–3.13 64 位。首次运行：

```powershell
python -m pip install -r requirements.txt
python mobile_server.py
```

手机需访问启动窗口显示的 HTTPS 局域网地址。源码模式下 `run_mobile_windows.bat` 用于启动手机服务，`run_windows.bat` 用于启动电脑桌面端。

## 5. 扫码运行特点

- 扫码时不访问第三方云识别服务，不请求外部 CDN。
- 浏览器原生检测在手机本机执行；兼容回退仅将一张裁切静态图传到同一局域网内的仓库电脑，由本地 ZXing-C++ 识别。
- 不上传连续视频流。
- 扫码运行不依赖公网，但手机与仓库电脑仍需要保持局域网连接。

## 6. 测试边界

源码测试和构建脚本检查不能替代 Windows 真正打包运行与安卓/iPhone 真机验收。V3.0 新增 iOS 证书安装引导和服务器端扫码回退；最终 EXE 生成后，应先在 iPhone Safari 完成根证书安装和摄像头授权，再验证扫码、入库、出库和数据库读写。夸克等第三方 iOS 浏览器还需单独验证。


# V3.0 安卓 / iPhone 双端兼容升级

## HTTPS 与 iPhone 首次接入
- 移除每次启动都会变化的 Werkzeug 临时自签名证书（`ssl_context="adhoc"`）。
- 使用 `cryptography` 在程序首次启动时生成持久的本地根 CA 和带当前局域网 IP SAN 的服务器证书；证书与私钥保存在 EXE 同级 `data\tls`，不会放进 PyInstaller 临时资源目录。
- 当电脑局域网 IP 变化时，仅重新签发服务器证书；根 CA 保持不变，已安装信任证书的手机无需因为 IP 变化而重新安装（访问地址仍应使用启动窗口显示的 IP）。
- 新增独立 HTTP 证书引导页（默认 TCP 5100–5110），只提供 iOS `.mobileconfig` 和公开根证书下载，不暴露库存查询、入库或出库 API。
- Windows 启动器增加 iPhone 证书设置地址、复制地址、本机查看说明和导出 `.mobileconfig` 文件功能。
- iOS 手动安装描述文件后，仍必须在「设置 > 通用 > 关于本机 > 证书信任设置」开启根证书完全信任。

## 扫码兼容性
- 保留安卓设备优先使用 Worker / 主线程 `BarcodeDetector` 的路径。
- 对不支持或未启用 `BarcodeDetector` 的浏览器，自动使用手机取帧、仓库电脑本地 ZXing-C++ 解码的兼容路径；iPhone 上稍微降低回退取帧频率，控制局域网和电脑负载。
- 优化 iOS 摄像头权限和非安全上下文错误提示；视频继续使用 `playsinline`，避免 iPhone 自动全屏。
- 扫码图片只通过同源 HTTPS 在可信任局域网内发送到仓库电脑，不使用第三方云识别。

## 升级与数据
- 正式构建脚本在替换便携发行目录时保留整个 `data` 目录，不只保留 `warehouse.db`，从而继续使用原来的 CA 私钥/根证书，减少 iPhone 重新信任的次数。
- 请备份 `data\warehouse.db`（库存数据）以及 `data\tls`（局域网 HTTPS 信任身份）。不要将 `root-ca.key`、`server.key` 分享给手机或其他人员。
- 运行端口：HTTPS 5000–5010；HTTP 证书引导 5100–5110。两者都仅供可信任的局域网使用，严禁映射到公网。

## 兼容性边界
- 本版本提供 iOS 标准配置描述文件和可信根证书安装流程；iPhone 必须完成手动完全信任步骤后才可以打开 HTTPS 页面。
- Safari 可作为 iPhone 摄像头兼容性基准。夸克等第三方 iOS 浏览器还受其自身 WebView 和相机权限实现影响，需在实际 iPhone 上验证；若网页可打开但摄像头无法启动，请先使用 Safari 测试。
- 当前开发环境无法代替真实 iPhone / 安卓机做实机摄像头测试，发布前建议按 README 中的测试清单验证。


## V3.1.4 手机扫码自动停止优化
扫码成功后，安卓和 iPhone 都会触发与手动“停止扫码”按钮完全相同的处理器，立即隐藏摄像头区域、停止媒体轨道并清理 video 资源；保留物料结果和紧凑入库/出库表单。短屏及窄屏设备增加进一步压缩布局。详情见 `README_V314_更新说明.txt`。


## V3.1.5 扫码成功后卸载摄像头视图
扫码成功后不再只对黑色摄像头框做 CSS 隐藏，而是直接执行与手动“停止扫码”按钮相同的 `stopCameraFromButton()`，停止摄像头轨道和识别任务、清空 video 资源，并将整个摄像头节点从 DOM 卸载。再次点击“开始扫码”时恢复原节点。安卓和 iPhone 的本机/电脑辅助识别路径共用该停止逻辑。详情见 `README_V315_扫码自动停止修复.txt`。
