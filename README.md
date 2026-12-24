# creo_mcp_pro

通过 Codex 或 WorkBuddy 连接本机运行的 Creo 2027，查询模型尺寸、统计多层装配的物料清单（BOM），或分批修改模型。

[下载 Codex 版](https://github.com/qianweighost/creo_mcp_pro/releases/download/v1.4.0/creo_mcp_pro-Codex-1.4.0.zip) · [下载 WorkBuddy 版](https://github.com/qianweighost/creo_mcp_pro/releases/download/v1.4.0/creo_mcp_pro-WorkBuddy-1.4.0.zip) · [版本记录](https://github.com/qianweighost/creo_mcp_pro/releases)

## 安装与连接

1. 准备 Windows x64、Python 3.11 或更高版本，以及已安装 J-Link 且许可有效的 Creo 2027。
2. 下载对应客户端的 ZIP，完整解压后运行 `Install.cmd`。首次安装需联网下载 Python 依赖。安装程序会创建独立环境、备份客户端配置并注册 `creo_mcp_pro`。
3. 手动打开 Creo 和目标装配体，重启客户端。输入「请用 creo_mcp_pro 读取当前装配体的零件数量和外形尺寸，不修改模型」验证连接。

如果 Creo 安装在默认目录之外，设置环境变量 `CREO_MCP_PRO_COMMON_FILES` 指向实际的 `Common Files` 目录即可，无需修改代码。默认值为 `D:\Program Files\CREO2027\Creo 2027.2.0.0\Common Files`。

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

## 可选配置

所有配置均可选，不设置时保持原有默认行为。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `CREO_MCP_PRO_COMMON_FILES` | `D:\Program Files\CREO2027\Creo 2027.2.0.0\Common Files` | Creo 的 `Common Files` 目录 |
| `CREO_MCP_PRO_JAVA` | `<项目目录>\jre\bin\java.exe` | 启动本地 CREOSON 桥接的 Java 可执行文件 |
| `CREO_MCP_PRO_CONFIG_PRO` | 未设置（使用 `D:\PTC\config.pro`） | 替换默认的 `D:\PTC\config.pro`；仍会检查程序目录与 Common Files 下的 `text\config.pro`。多个路径用系统路径分隔符（Windows 为 `;`）分隔 |
| `CREO_MCP_PRO_EXPORT_DIRS` | 未设置（不限制） | 允许导出/备份的目标目录白名单，多个目录用系统路径分隔符分隔；设置后越界导出会被拒绝 |
| `CREO_MCP_PRO_RUNS` | `~\.creo_mcp_pro\runs` | `batch_edit` 日志目录 |
| `CREO_MCP_PRO_START_TIMEOUT` | `30` | 等待桥接进程输出 `PORT=` 的秒数 |

动态工具调用会先经过参数校验（必填项与参数类型；`batch_edit` 还会拒绝未知参数），参数不合法时不会启动桥接进程。桥接启动超时或提前退出时会清理子进程，并在错误信息中附带最近输出。

## 测试

```powershell
python -m unittest discover -s tests -v
```

测试不依赖 Creo、Java 或第三方 Python 包，使用桩对象覆盖工具注册、默认行为、参数校验、桥接握手/超时/清理、批量日志与中断核对、导出白名单和配置诊断。

本项目通过 CREOSON 连接 Creo，不包含 MechDog 的原生干涉检查。本次更新没有修复该项目的窗口激活崩溃。
