# Tile ECO Dashboard v4

定位：

```text
主 HTML：项目负责人 + group leader 的管理视角
Tile HTML：tile owner / timing owner / 专家的 debug 视角
```

页面产物：

```text
reports/
  latest.html
  history.html
  manifest.csv
  run_metrics.csv
  latest/
    index.html
    data/
      tile_report_discovery.csv
      tile_version_quality.csv
      tile_timing_long.csv
      tile_drv_long.csv
      tile_issue_cluster_summary.csv
      tile_current_status.csv
      tile_group_summary.csv
      tile_risk_score.csv
    tile/
      <tile>.html
  daily/<YYYYMMDD>/
    index.html
    data/
    tile/
  snapshots/<YYYYMMDD_HHMM>/   # 仅 --archive 手动冻结时生成
    index.html
    data/
    tile/
```

## 快速测试

```bash
python tile_eco_dashboard.py init-sample --out .
python tile_eco_dashboard.py run --config config/tile_eco_dashboard.yaml
firefox reports/latest.html
```

## 真实环境使用

1. 修改 `config/tile.list`：

```csv
group,group_leader,tile,owner
dnoc,Leader_DNOC,dnoc_core,Owner_A
dnoc,Leader_DNOC,dnoc_dma,Owner_B
soc,Leader_SOC,soc_bus,Owner_C
dpc,Leader_DPC,dpc_ctrl,Owner_D
```

2. 修改 `config/tile_eco_dashboard.yaml`：

```yaml
policy_file: tile_eco_policy.yaml
input:
  tile_root: /path/to/tile_runs
  tile_list: config/tile.list
```

如果要调整 risk/priority 的权重、分数段、DRV 阈值或 timing 阈值，改 `config/tile_eco_policy.yaml`。主脚本会在读取 dashboard config 时自动合并这个 policy 文件。

首页的 `指定 Corner 时序表` 用 `representative_corners.group_rules` 配置。默认筛选项是 `全部 Corner 最差`：每个 tile/check 只显示当前 active corner 里的整体最差 corner，避免把所有 corner 铺满首页。内置筛选还提供 `func 最差`、`scanshift 最差`、`scancapture 最差`，它们分别在对应 corner 范围内选整体最差 corner；这几类都不是按 path group 各自混合取最差，而是保留“一行一个 corner”的 debug 语义。筛选框里也会列出配置的代表 corner 规则，例如 `tt75 setup`、`ss675 setup`、`func hold`；切到这些筛选项时，表格显示对应规则命中的实际 corner。若当前版本没有该配置 corner，脚本会向前查找该 tile 的历史 VALID 版本；仍找不到时保留一行 `MISSING_RULE_CORNER`，方便看出配置缺口。每个单元格格式是 `WNS / TNS / NUM`，颜色直接来自 `timing_thresholds` 判出的 RED/ORANGE/YELLOW/GREEN，不是额外一套展示评分。

详情页 `版本与审计` 的版本历史包含 `报告时间`。该字段直接来自 `pt.rpt` 文件修改时间；版本名或 report 路径中的时间只用于版本排序。10 分钟扫描时间仍属于 dashboard 快照/历史信息，不混入单个版本的报告时间。

`Configured DRV Board` 复用同一个 configured corner，横向展开 DRV 类型；输出 CSV 是 `data/tile_configured_drv_board.csv`：

```yaml
representative_corners:
  board_path_groups:
    - reg2reg
    - reg2cgate
    - reg2rams
    - rams2reg
    - rep_reg2reg
  board_drv_types:
    - clk_tran
    - data_tran
    - clk_double_switch
    - noise_all_vio
    - max_cap
    - max_fanout
    - min_period
    - min_pulse_width
    - noise_height
    - clock_noise_height
    - non_clk
    - Not_Annotated
    - data_deltaDelay
    - clk_deltaDelay
  group_rules:
    dnoc:
      setup:
        label: tt75 setup
        include:
          - "*tt0p75v85c*setup*"
    dpc:
      setup:
        label: tt75 setup
        include:
          - "*tt0p75v85c*setup*"
    soc:
      setup:
        label: ss675 setup
        include:
          - "*ssgnp0p675*setup*"
```

临时不关心某个评分因素时，可以在 policy 文件里关闭对应 `enabled`。例如不让 GC 特殊 corner 影响排序分和 priority override：

```yaml
risk_score:
  gc_special:
    enabled: false
```

关闭评分因素只影响 risk/priority 排序，不会隐藏 detail 页面里的原始 timing/DRV 数据。

如果要让某类 corner 不参与主因、评分和 signoff，使用 `skip_corners`。过滤发生在 corner 分类之前，所以 `pt_func_xxx_gc` 命中 `*_gc` 后不会再被当成 func 进入决策链路。匹配到的 row 会标记为 `IGNORED_BY_POLICY`，仍保留在 tile detail 和 CSV 里用于 debug：

```yaml
policy:
  skip_corners:
    enabled: true
    corner_classes:
      - gc
    patterns:
      - "*_gc"
      - "*_gc_*"
```

`corner_classes: [gc]` 会忽略已经归类成 GC 的 row，适合 `pt_gc_xxx_hold` 这类 GC 关键字在前面的命名；`patterns` 适合补充项目内特殊后缀命名。

不建议默认忽略 `unknown_corner`，除非已经确认它是无效噪声；否则可能把 parser 没识别到 corner 的问题藏掉。

3. 运行：

```bash
python tile_eco_dashboard.py run --config config/tile_eco_dashboard.yaml
```

4. 每 10 分钟刷新当前状态：

```bash
*/10 * * * * cd /path/to/work && python tile_eco_dashboard.py run --config config/tile_eco_dashboard.yaml
```

5. 需要冻结重大节点证据时手动 archive：

```bash
python tile_eco_dashboard.py run --config config/tile_eco_dashboard.yaml --archive
```

## 关键逻辑

### 1. Group 是一级管理对象

主 HTML 包含 Project Summary、Group Board、Tile Worklist。Group leader 不需要单独页面，在主 HTML 用 Group Board 和 group filter 完成；点击 tile 名直接进入该 tile 的 detail HTML。

### 2. 每个 tile 一个独立 HTML

Tile detail 是全宽页面，不横向塞在右侧。里面包含：

```text
结论层
Issue Cluster 表
Representative Corner 表
Timing Summary 表
DRV Summary 表
Version History
Risk Score Breakdown
Audit
```

### 3. Issue Cluster

```text
issue_key = timing_scope + corner_class + check_type + path_group
```

这用于处理 100+ corner 中大量重复 fail 的真实 signoff 场景。

### 4. corner_class

```text
func  常规功能 corner
scan  scan/test corner
gc    国产工艺 / 特殊工艺 corner
other 未识别
```

`gc` 优先级高于 `scan/func`，避免特殊 corner 被普通 func 分类吞掉。

### 5. latest、daily 与历史保留

默认模式是 `daily_latest`。每次运行只刷新当前视图，并保留当天最终 HTML：

```text
reports/latest.html -> latest/index.html
reports/latest/ -> 当前最新状态，每 10 分钟覆盖
reports/daily/<YYYYMMDD>/ -> 当天报告，每 10 分钟覆盖；跨天后自然成为当天最终报告
reports/history.html -> 只列 daily 每天一份 HTML
reports/manifest.csv -> 每天一行，重复运行覆盖当天行
reports/run_metrics.csv -> 每次运行追加轻量汇总指标
```

默认不再保留每 10 分钟一份完整 HTML snapshot。只有显式 `--archive` 时才写入：

```text
reports/snapshots/<YYYYMMDD_HHMM>/
```

适合在重大 ECO 节点、signoff review 前、发给领导前手动冻结证据。

## 如果没有解析到 timing rows

先检查：

```bash
cat reports/latest/data/tile_report_discovery.csv
cat reports/latest/data/tile_version_quality.csv
cat reports/latest/data/tile_timing_long.csv
```

常见原因：

```text
1. version_id 抽取错误
2. pt.rpt 的 timing 表列顺序与脚本假设不同
3. pt.rpt 里没有纯数字 WNS/TNS/NUM 三列
4. corner 名称不含 func/scan/gc/pt_，需要补 classification 规则
```
