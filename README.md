# creo_mcp_pro

通过 Codex 或 WorkBuddy 连接本机运行的 Creo 2027，查询模型尺寸、统计多层装配的物料清单（BOM），或分批修改模型。

[下载 Codex 版](https://github.com/qianweighost/creo_mcp_pro/releases/download/v1.4.0/creo_mcp_pro-Codex-1.4.0.zip) · [下载 WorkBuddy 版](https://github.com/qianweighost/creo_mcp_pro/releases/download/v1.4.0/creo_mcp_pro-WorkBuddy-1.4.0.zip) · [版本记录](https://github.com/qianweighost/creo_mcp_pro/releases)

## 安装与连接

1. 准备 Windows x64、Python 3.11 或更高版本，以及已安装 J-Link 且许可有效的 Creo 2027。
2. 下载对应客户端的 ZIP，完整解压后运行 `Install.cmd`。首次安装需联网下载 Python 依赖。安装程序会创建独立环境、备份客户端配置并注册 `creo_mcp_pro`。
3. 手动打开 Creo 和目标装配体，重启客户端。输入「请用 creo_mcp_pro 读取当前装配体的零件数量和外形尺寸，不修改模型」验证连接。

如果 Creo 安装在其他目录，请先核对 `creo_mcp_pro.py` 中的 `common` 路径。

## 常用工具

| 任务 | 工具 |
| --- | --- |
| 读取当前模型和工作目录 | `session_summary` |
| 查看桥接进程状态、检查配置 | `session_health`、`config_diagnostics` |
| 统计装配层级和用量、比较装配体 | `assembly_report`、`assembly_compare` |
| 预览或执行批量编辑 | `batch_edit` 默认只校验参数，传入 `apply=true` 才执行 |
| 查询批次日志 | `run_status` |

## v1.4.0 批量操作说明

- 打开模型时默认不显示、不激活窗口。需要查看模型时可显式传入 `display=true` 和 `activate=true`。
- 未指定约束时，默认采用打包放置，减少交互式定位弹窗。打包放置后仍需核对装配约束。
- 每批最多执行 5 步，每步开始和结束时都写入本地日志。遇到错误立即停止，不自动重试写操作。

**中断后先核对模型。** 用 `run_status` 查询批次编号。若某一步只有开始记录，请先确认它是否已经生效，避免重复插入组件。日志不会自动保存或回滚模型。

本项目通过 CREOSON 连接 Creo，不包含 MechDog 的原生干涉检查。本次更新没有修复该项目的窗口激活崩溃。
