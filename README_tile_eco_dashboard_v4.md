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
python tile_eco_dashboard_v4.py init-sample --out .
python tile_eco_dashboard_v4.py run --config config/tile_eco_dashboard.yaml
firefox reports/latest.html
```

## 真实环境使用

1. 修改 `config/tile.list`：

```csv
group,group_leader,tile,owner
dnoc,Leader_DNOC,dnoc_core,Owner_A
soc,Leader_SOC,soc_bus,Owner_C
```

2. 修改 `config/tile_eco_dashboard.yaml`：

```yaml
policy_file: tile_eco_policy.yaml
input:
  tile_root: /path/to/tile_runs
  tile_list: config/tile.list
```

如果要调整 risk/priority 的权重、分数段、DRV 阈值或 timing 阈值，改 `config/tile_eco_policy.yaml`。主脚本会在读取 dashboard config 时自动合并这个 policy 文件。

临时不关心某个评分因素时，可以在 policy 文件里关闭对应 `enabled`。例如不让 GC 特殊 corner 影响排序分和 priority override：

```yaml
risk_score:
  gc_special:
    enabled: false
```

关闭评分因素只影响 risk/priority 排序，不会隐藏 detail 页面里的原始 timing/DRV 数据。

3. 运行：

```bash
python tile_eco_dashboard_v4.py run --config config/tile_eco_dashboard.yaml
```

4. 每 10 分钟刷新当前状态：

```bash
*/10 * * * * cd /path/to/work && python tile_eco_dashboard_v4.py run --config config/tile_eco_dashboard.yaml
```

5. 需要冻结重大节点证据时手动 archive：

```bash
python tile_eco_dashboard_v4.py run --config config/tile_eco_dashboard.yaml --archive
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
