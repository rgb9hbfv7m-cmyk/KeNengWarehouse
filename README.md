# 科能仓库管理系统 V3.1.6

本仓库用于发布科能仓库管理系统 Windows 版本。Release 附件包括完整源码 ZIP、Windows 便携版 ZIP 和主程序 EXE。

推荐下载：进入 GitHub Releases，下载 KeNengWarehouse_Windows_Portable_V3.1.6.zip，解压后运行 KeNengWarehouse.exe。

注意：当前采用 PyInstaller onedir 部署。单独的 KeNengWarehouse.exe 需要与同目录的 _internal 文件夹配套，建议始终使用便携版 ZIP。

升级时保留 data 目录，其中可能包含库存数据库和局域网 TLS 证书。不要公开数据库、设备私钥或证书私钥；程序只应在可信任的局域网使用，不要将服务端口暴露到公网。

版本记录见 CHANGELOG.md。
