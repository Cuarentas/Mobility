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

## 说明
使用前请阅读仓库 README 中的免责声明。

## v0.30.0
- 策略组：配置项中可添加策略组（最低延迟/故障转移/轮询），启动时自动选用
- 链式代理：可选前置节点，Xray dialerProxy / Mihomo dialer-proxy
- 自定义配置：JSON/YAML 片段深度合并进核心配置
- 自定义出站：freedom/blackhole/dns/socks/http，路由可引用 tag
- 取消搜索/URL 多次对齐刷新，仅启动对齐一次
