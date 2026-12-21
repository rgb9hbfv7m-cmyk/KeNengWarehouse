# 科能仓库管理系统 V3.2.1

Windows 电脑端管理 + Android / iPhone 局域网扫码。项目采用 Python、Tkinter、Flask、SQLite；扫码识别优先在手机本机执行，兼容回退由仓库电脑本地 ZXing-C++ 完成。

## V3.2.1 更新

- 清理无效零库存库位：完全出库后删除该库位的当前库存余额行，不再在库存查询中显示 0.00 的旧库位。
- 首次升级时清理旧数据库中所有零库存余额行；历史出入库流水保留，最新推荐库位仍从流水记录中获取。
- Excel/手机零数量库位更新不再创建空库存余额行；电脑端、手机端库存列表只显示实际有库存的库位。

- 全系统数量精度统一为两位小数：手机端、电脑端、库存统计、汇总、出入库流水及 Excel 导出统一显示两位小数。
- 电脑端数量输入离开输入框时，合法数值自动补齐为两位小数；手机端数量输入也会显示两位小数。入库、出库和 Excel 导入支持最多两位小数（例如 0.25、1.50）；超过两位小数会明确提示，不会静默截断。
- 数据库以 Decimal 方式执行数量校验和加减；旧数据库中的余额及历史流水数量字段在首次启动时一次性规范到两位小数。

- 手机端扫码结果卡片只保留当前库存库位信息，移除底部重复的历史库位行和空白行；当前库位及总库存显示不变。

- 手机端扫码查询结果中的当前库存库位明细，每行只显示“库位：7”，不再显示该库位数量；“总库存”数量继续显示。仅修改结果卡片显示，不影响库存和库位数据。

- 手机端入库数量允许为 0：仅调整已建档物料的库位，不改变库存总量。
- 原物料分布在多个库位时，现有数量合并至新库位，旧库位当前记录清除。
- 电脑端日志类别记录为“库位调整”；原有历史流水保留。
- 调整后手机查询优先推荐最近设置的目标库位；出库数量仍必须大于 0。

## Windows 免依赖便携版构建

**构建要求：** Windows 10/11 x64、Python 3.10–3.13 x64、首次构建可访问 Python 包索引。最终用户无需安装 Python。

1. 将源码解压到英文路径，例如 `D:\KeNengWarehouse`。
2. 双击 `build_windows_release.bat`。脚本自动创建 `.build_venv`、安装 requirements 和 PyInstaller，并使用 `warehouse_build.spec` 打包。
3. 输出目录：`release\KeNengWarehouse_Portable\`；压缩包：`release\KeNengWarehouse_Windows_Portable_V3.2.1.zip`。
4. 发行采用 PyInstaller onedir：`KeNengWarehouse.exe` 必须与 `_internal` 文件夹一起分发，不能只复制 EXE。

## 日常使用与升级

- 双击 `KeNengWarehouse.exe` 启动图形启动器。
- 手机与电脑连接同一可信任局域网，使用启动器显示的 HTTPS 地址。
- iPhone 首次使用需下载并安装描述文件，并在“设置 > 通用 > 关于本机 > 证书信任设置”开启根证书完全信任。
- 升级前退出程序，备份并保留整个 `data` 文件夹（包括 `data\warehouse.db` 和 `data\tls`）。不要把 CA/服务器私钥分享给其他人。
- 服务仅供可信任局域网使用；不要配置公网端口映射。HTTPS 业务端口 5000–5010，HTTP 证书引导端口 5100–5110。

详细手机配置、扫码和网络说明见本文件后续章节及 `docs/`（如有）。

## 源码运行

```powershell
python -m pip install -r requirements.txt
python mobile_launcher.py
```

## 测试

```powershell
python -m pip install pytest
python -m pytest -q
```

部分 HTTP 路由测试需要 Flask；完整测试请在安装 `requirements.txt` 后运行。Android / iPhone 摄像头与 Windows EXE 仍需在真实设备上验收。

## 数据安全

数据库和证书保存在程序目录 `data` 下，日志位于 `logs`。请定期备份整个 `data` 文件夹。SQLite 数据库不应由多台电脑通过共享盘同时读写。
