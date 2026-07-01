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
  snapshots/<YYYYMMDD_HHMM>/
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
input:
  tile_root: /path/to/tile_runs
  tile_list: config/tile.list
```

3. 运行：

```bash
python tile_eco_dashboard_v4.py run --config config/tile_eco_dashboard.yaml
```

4. 每 10 分钟刷新：

```bash
*/10 * * * * cd /path/to/work && python tile_eco_dashboard_v4.py run --config config/tile_eco_dashboard.yaml
```

## 关键逻辑

### 1. Group 是一级管理对象

主 HTML 包含 Project Summary、Group Board、Tile Worklist。Group leader 不需要单独页面，在主 HTML 用 Group Board 和 group filter 完成。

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

### 5. latest 与历史保留

每次运行生成固定 snapshot，并更新：

```text
reports/latest.html -> 最新 snapshot
reports/history.html -> 历史索引
reports/manifest.csv -> 历史 CSV 索引
```

历史 snapshot 内的 tile detail 链接相对当前 snapshot，不会误跳到 latest。

## 如果没有解析到 timing rows

先检查：

```bash
cat reports/snapshots/<snapshot>/data/tile_report_discovery.csv
cat reports/snapshots/<snapshot>/data/tile_version_quality.csv
cat reports/snapshots/<snapshot>/data/tile_timing_long.csv
```

常见原因：

```text
1. version_id 抽取错误
2. pt.rpt 的 timing 表列顺序与脚本假设不同
3. pt.rpt 里没有纯数字 WNS/TNS/NUM 三列
4. corner 名称不含 func/scan/gc/pt_，需要补 classification 规则
```

