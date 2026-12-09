<div align="center">

# Mobility

**Windows 便携版 · 多核心代理客户端**

[![Release](https://img.shields.io/github/v/release/Cuarentas/Mobility?style=flat-square)](../../releases)
[![Downloads](https://img.shields.io/github/downloads/Cuarentas/Mobility/latest/total?style=flat-square)](../../releases/latest)
[![Stars](https://img.shields.io/github/stars/Cuarentas/Mobility?style=flat-square)](../../stargazers)
[![Platform](https://img.shields.io/badge/platform-Windows-0078D6?style=flat-square)](#)
[![Core](https://img.shields.io/badge/core-Xray%20%7C%20sing--box%20%7C%20Mihomo%20%7C%20Hysteria-2ea44f?style=flat-square)](#)
[![License](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)

解压即用 · Xray / sing-box / Mihomo / Hysteria · 订阅测速 · 系统代理 / TUN

[下载最新版](../../releases/latest) · [提交问题](../../issues/new/choose) · [贡献指南](CONTRIBUTING.md)

</div>

---

## 目录

- [简介](#简介)
- [功能特性](#功能特性)
- [内置组件](#内置组件)
- [快速开始](#快速开始)
- [免责声明](#免责声明)
- [Star History](#star-history)

---

## 简介

Mobility 是面向 Windows 的绿色便携代理客户端，目标是在尽量少的配置步骤下完成：

1. 导入订阅 / 节点
2. 测速并选择可用节点
3. 一键启动本地代理（系统代理或 TUN）

构建流水线会在打包阶段自动下载并写入 **Xray-core**、**sing-box**、**Mihomo**、**Hysteria** 以及 **geoip / geosite / wintun**，用户无需再单独寻找核心文件。

---

## 功能特性

### 代理与核心

| 能力 | 说明 |
| --- | --- |
| 多核心 | Xray / sing-box / Mihomo / Hysteria，可按协议分别指定 |
| 协议 | VMess、VLESS、Trojan、Shadowsocks、SOCKS、Hysteria2、TUIC 等 |
| 入站 | 本地 SOCKS / HTTP（端口可配置） |
| 系统代理 | 启动时写入、停止时还原 Windows 代理设置 |
| TUN | 系统级流量接管（需管理员权限） |
| 路由模式 | 规则模式 / 全局模式 / 直连模式 / PAC |

### 订阅与节点

| 能力 | 说明 |
| --- | --- |
| 多订阅 | 在线 / 本地 / 单节点 / 收藏分组 |
| 导入 | 订阅 URL、剪贴板、本地文件、扫码 |
| 测速 | 全部 / 所选分组，并发可调 |
| 其它 | 延迟排序、拖拽、备注标签、重复节点询问 |

### 界面与系统

| 能力 | 说明 |
| --- | --- |
| 托盘 | 最小化到托盘、快捷启停 |
| 日志 | 运行日志、过滤、复制/清空、高度可调 |
| 更新 | 检查软件更新；核心与规则可手动更新 |
| 主题 | 外观主题、界面字体大小 |

---

## 内置组件

每次 GitHub Actions 构建会从官方 Release 拉取并打入安装包：

| 文件 | 来源与用途 |
| --- | --- |
| `core/xray.exe` | [XTLS/Xray-core](https://github.com/XTLS/Xray-core) — 默认协议出站 |
| `core/sing-box.exe` | [SagerNet/sing-box](https://github.com/SagerNet/sing-box) — TUN / 完整出站 |
| `core/mihomo.exe` | [MetaCubeX/mihomo](https://github.com/MetaCubeX/mihomo) — Clash Meta 兼容 |
| `core/hysteria.exe` | [apernet/hysteria](https://github.com/apernet/hysteria) — Hysteria 核心 |
| `core/geoip.dat` | [v2fly/geoip](https://github.com/v2fly/geoip) — IP 分流数据 |
| `core/geosite.dat` | [v2fly/domain-list-community](https://github.com/v2fly/domain-list-community) — 域名分流数据 |
| `core/wintun.dll` | WireGuard 用户态驱动 — Windows TUN |

> 请勿单独移动 `Mobility.exe` 而丢掉 `core` 目录，否则无法启动核心。

---

## 快速开始

1. 从 [Releases](../../releases/latest) 下载 **Mobility.zip** 并解压（保留 `core` 文件夹）
2. 运行 `Mobility.exe`
3. 加载订阅或导入节点 → 测速 → 启动

---

## 免责声明

1. 本软件仅供学习、研究与网络技术交流使用，请在符合当地法律法规的前提下使用。
2. 使用本软件访问任何网站、服务或内容所产生的后果，由用户自行承担。
3. 作者与贡献者不对因使用或无法使用本软件而导致的任何直接或间接损失负责。
4. 请勿将本软件用于任何违法、侵权或破坏网络安全的行为。
5. 继续下载、安装或使用即表示您已阅读并同意本声明。

---

## Star History

[![Star History Chart](https://api.star-history.com/svg?repos=Cuarentas/Mobility&type=Date)](https://star-history.com/#Cuarentas/Mobility&Date)

---

## 构建与发布

本仓库通过 GitHub Actions 自动打包。功能变更请同步维护 `FEATURES.md`。

