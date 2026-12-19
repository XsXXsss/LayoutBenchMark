# LayoutBenchMark

SKY130 模拟版图评审标准与代码。**v0.5 用于同题试评。** 评审方先确认 GDS、设计规则和网表一致性，再检查项目约束，最后对证据齐全的版图计算几何质量分。跨摆位排名尚未校准。

[评分细则](ANALOG_LAYOUT_SCORECARD_SKY130.md) · [离线阅读版](评分细则.html) · [计分函数](scorecard.py) · [物理验证](bridge_review.py) · [测试输入写法](test_review.py)

## 输入和输出

| 入口 | 评审方需要的输入 | 产物 |
|---|---|---|
| [计分](score.py) | 已核实的三项准入、项目检查、测量值及独立冻结的参考 | JSON，包含状态、总分、分项、缺失证据和退化项 |
| [执行 DRC 与 LVS](bridge_review.py) | 带端口的 GDS、固定任务、SKY130 规则、已配置的 Bridge Lite 和 KLayout | 原生 DRC 标记、LVS 比对库、端口结果、日志、回执 |
| [核对原生报告](review_sky130.py) | 同次运行的原生文件和由评审方独立保存的回执摘要 | `report.json`，只判定 GDS、DRC、LVS。输入无法核实时保留错误信息 |
| [项目归档回放](review_sky130.py) | 原项目的冻结 LLIR、OA 回读几何、布线计划、规则、检查记录和依赖 | 私有评审目录中的 `index.html` 与 `report.json` |

**新提交的 GDS 只进入物理验证。** 目前的适配器针对第 33 题施密特触发器。新的设计还要独立取得匹配、隔离、供电等实测证据和合法参考，才能计算质量分。不能把归档样例的几何、端口或签认结果套到新 GDS 上。

本仓库只发布标准、评审程序、阅读页和测试代码。网表、版图、PDK、项目归档、凭据、实测结果及运行环境由评审方另行提供。

## 计分与测试

建议使用 Python 3.12。计分入口只依赖标准库。几何测试、物理报告解析和细则生成需要安装相应依赖。

```sh
python -m pip install -r requirements.txt
python -X utf8 -m unittest discover -v
python -X utf8 build_handbook.py
```

普通环境执行合成测试。缺少项目工作区时，依赖原生实物的测试显示跳过。若设置了 `LAYOUTBENCH_WORKSPACE` 环境变量，程序将使用该工作区中的受信输入和内部工具。

### 使用独立测量值

评审方管理两份 JSON 文件。候选提交者只能提交版图和任务指定的材料，不能自行决定过关状态或参考值。

| 文件 | 字段 |
|---|---|
| `evidence.json` | `gates` 存放 `gds`、`drc`、`lvs`。另含 `project` 和 `measurements`。测量项为 `area`、`h`、`groups`、`signals`、`critical_geometry`、`power` |
| `reference.json` | `area`、`groups`、`trees`、`critical`、`power`、`limits`。冻结对象清单、参考长度、过孔及接头数、供电要求、各项保护方向和容差 |

```sh
python -X utf8 score.py --evidence evidence.json --reference reference.json --out score.json
```

两份文件必须使用相同的长度、面积单位和对象标识。比例按 0 至 1 表示。命令不会覆盖已有输出。退出码 0 表示评分条件齐备，1 表示不可排名，2 表示输入或命令错误。退出码不能替代原生 DRC 与 LVS 判定。

可用以下代码检查数据结构。它只使用内存中的合成值，无需实际网表或 GDS。

```python
from test_review import synthetic
from score import calculate

gates, project, measurements, reference = synthetic()
evidence = dict(gates=gates, project=project, measurements=measurements)
assert calculate(evidence, reference)["score"] == 100
gates["drc"] = "FAIL"
assert calculate(evidence, reference)["score"] == 0
```

合成测试为方便构造输入而从初值建立保护限值。正式评审必须在接收候选前独立冻结限值。禁止使用候选自身生成其参考或授权文件。

## 第 33 题物理检查

检查器固定使用 [AnalogLayoutWorld 指定版本](https://github.com/Nova-Silicon/AnalogLayoutWorld/tree/312c3a02635de9b8c74eac00f784a164c1ddbe0b) 的参考电路、规则和解析程序。顶层为 `schmitt_trigger`，端口顺序为 `dvdd in out dvss`，衬底为 `dvss`。检查器验证原始文件和选项，禁止自行替换规则。

在未设置项目工作区变量时，可将受信上游检出到本仓库的本地忽略目录。

```sh
git -c core.autocrlf=false clone --no-checkout https://github.com/Nova-Silicon/AnalogLayoutWorld.git .upstream
git -C .upstream -c core.autocrlf=false checkout --detach 312c3a02635de9b8c74eac00f784a164c1ddbe0b
```

执行 DRC、LVS 需要评审方已经配置的 Virtuoso Bridge Lite，以及其主机上的 KLayout 0.30.12 批处理程序。Python 的 klayout 包用于读取报告。以下 PowerShell 示例中的路径变量由评审方提供，输出目录应为新目录。

```powershell
$run = Join-Path 'runs' ([guid]::NewGuid().ToString('N'))
python -X utf8 bridge_review.py --bridge $env:BRIDGE_HOME --klayout $env:REMOTE_KLAYOUT --gds $env:SUBMISSION_GDS --out "$run/eda"
if ($LASTEXITCODE -ne 0) { throw "物理工具执行失败" }
$receipt = (Get-FileHash -LiteralPath "$run/eda/receipt.json" -Algorithm SHA256).Hash.ToLowerInvariant()
python -X utf8 review_sky130.py --checks "$run/eda" --receipt-sha $receipt --out "$run/checks"
```

回执摘要必须在受信运行结束时立即保存，不能从候选自报的目录采信。即使工具进程返回 0，检查器仍须解析原生标记和网表比对库。仅执行三项准入时，质量证据仍缺失，检查 `physical.gates` 判断三项结果。

原项目成员可在设置 `LAYOUTBENCH_WORKSPACE` 后运行 `python -X utf8 review_sky130.py --out runs/replay` 回放已冻结的第 33 题。回放会校验项目记录，依赖完整内部工作区，输出可能内嵌受限网表。请将输出保留在评审端。

## 如何理解分数

| 状态 | 含义 |
|---|---|
| `FAIL` | 已确认物理准入失败，0 分 |
| `UNVERIFIED` | 必需证据不足，分数为空 |
| `PROJECT_FAIL` | 物理准入通过，项目要求或退化保护失败，不进入合格排名 |
| `PASS` | 适用证据完整，按布局 25、匹配 25、信号走线 35、供电 15 试算 |

v0.5 保留原计分公式。仅在同题且参考固定时解释分差。随摆位变化的参考可能导致更长的走线得分更高。受方向限制的金属层上，同层转弯计数无法代表端到端转向。没有匹配组时，十项完整计分入口不允许自动跳过。缺测、待审、确实不适用须分别记录。

本项目不提供 PEX、后仿、EM、IR 或代工厂签核结论。外部的测试题、工艺规则和工具遵循各自的条款。
