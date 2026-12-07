<div align="center">

# Mobility

**Windows 便携版 · 多核心代理客户端**

[![Release](https://img.shields.io/github/v/release/Cuarentas/Mobility?style=flat-square)](../../releases)
[![Downloads](https://img.shields.io/github/downloads/Cuarentas/Mobility/latest/total?style=flat-square)](../../releases/latest)

当前版本：**v0.0.0** · 解压即用 · Xray / sing-box / Mihomo / Hysteria · 订阅测速 · 系统代理 / TUN

[下载最新版](../../releases/latest) · [提交问题](../../issues/new/choose) · [贡献指南](CONTRIBUTING.md)

</div>

---

## 简介

Mobility 是面向 Windows 的绿色便携代理客户端。构建时自动写入 **四核心**：Xray-core、sing-box、Mihomo、Hysteria，以及 geoip / geosite / wintun。

1. 导入订阅 / 节点
2. 测速并选择可用节点
3. 一键启动本地代理（系统代理或 TUN）

## 功能说明

# Mobility 功能说明（随版本维护）

> 本文件由开发维护；GitHub Actions 构建时会自动写入 README，请随功能变更更新本节。

## 核心能力
- **四核心内置**：Xray、sing-box、Mihomo、Hysteria（构建写入 core/，可在「更新核心」中分别检查/更新）
- 多核心：Xray / sing-box / Mihomo / Hysteria（可自动或按协议指定）
- 协议：VMess / VLESS / Trojan / Shadowsocks / SOCKS / Hysteria2 / TUIC / anytls / WireGuard / MASQUE 等
- 订阅：多订阅分组（在线 / 本地 / 单节点 / 收藏），更新状态显示
- 节点：并行测速、分组测速、延迟排序、拖拽排序、备注与标签、重复导入询问（覆盖/保留）
- 路由：规则/全局/直连/PAC；自定义域名与 IP；规则预览
- TUN：可选 TUN 模式（需管理员与 wintun）
- 系统代理：启动设置 / 退出还原，降低对其它客户端影响
- 托盘：启动停止、模式切换、查看状态、托盘网速（图标标题）
- 健康巡检与重要事件通知（默认开启）
- 备份/恢复完整配置；核心与 Geo 规则在线更新
- 启动失败诊断（端口占用、核心缺失等）

## 界面
- 节点列表分组折叠；右侧设置与功能键
- 运行日志：颜色区分；高度随窗口调整
- 热键设置、核心设置二级窗口

## 构建产物
- 便携包：主程序 + core（xray / sing-box / mihomo / hysteria）+ 规则文件

## 内置组件

| 文件 | 说明 |
| --- | --- |
| core/xray.exe | XTLS/Xray-core |
| core/sing-box.exe | SagerNet/sing-box |
| core/mihomo.exe | MetaCubeX/mihomo |
| core/hysteria.exe | apernet/hysteria |
| core/geoip.dat | IP 分流数据 |
| core/geosite.dat | 域名分流数据 |
| core/wintun.dll | Windows TUN |

## 快速开始

1. 从 Releases 下载 Mobility.zip 并解压（保留 core 目录）
2. 运行 Mobility.exe
3. 加载订阅或导入节点 → 测速 → 启动

## 构建与发布

GitHub Actions 自动打包。请在增删功能时同步更新 `FEATURES.md`，构建会把它写入本 README。

