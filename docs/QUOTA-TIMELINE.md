# 额度历史查询与图表数据

`quota_timeline.py` 只处理调用方提供的内存快照。不读写历史文件，不访问网络、AG CLI 或账户，也不依赖 Qt 或 `quota_history.py`。

```python
from datetime import UTC, datetime, timedelta, timezone
from quota_timeline import query_timeline

view = query_timeline(
    snapshots,
    group="Gemini",
    window="5h",
    period="7d",
    display_tz=timezone(timedelta(hours=8)),
    now=datetime(2026, 1, 4, 12, tzinfo=UTC),
)
for segment in view.segments:
    # 每一段单独绘制，横轴用绝对时间，标签按显示时区格式化。
    coordinates = [(p.captured_at.timestamp(), p.remaining_fraction) for p in segment.points]
```

快照需有时区感知的 `captured_at`，及 `groups`（组名映射到 `quota_contract.Bucket` 序列）。只选择与 `group`、`window` 精确匹配的桶。调用方必须提供时区对象与时区感知的 `now`；查询不会猜测本机时区或读取本机时钟。快照顺序不影响结果，晚于 `now` 的采样不参与查询。

| 字段 | 用法 |
| --- | --- |
| `view.points` | 按真实采样时间从早到晚的实测点。同一天的不同时间分别保留。每点含 `captured_at`、原始 `remaining_fraction`（0–1，不四舍五入）和 `resets_at`。两个时间都转为指定显示时区，所表示的时刻不变。 |
| `view.days` | 按当地日历日期排序。每项含 `day`、当天的 `points`、当天的 `gaps`。 `"7d"` / `"30d"` 含今天及前 6 / 29 天，不按固定 24 小时回推。 `"all"` 从最早到最晚不晚于 `now` 的输入快照，保留中间空日；没有快照时返回空。 |
| `day.gaps` | 没有快照的日期是 `missing_day`（`captured_at=None`）。快照缺组、缺周期、同组周期多桶，以及同一时刻读数冲突时，分别标为 `missing_group`、`missing_window`、`ambiguous_bucket`、`conflicting_snapshot`，附实际采样时刻。不是零余额。 |
| `view.segments` | 每段的 `points` 可以独立渲染，不得跨段或在间断中补点。缺日或不可用读数都会断段，哪怕发生在同一天。若段前可识别到计划重置界线，`scheduled_reset_at` 为显示时区下的计划重置时刻，否则为 `None`。 |
| `view.total_tokens` | 始终是 `None`。现有 CLI 的 `usage.total_tokens` 是命令或会话上下文数据，未在本机证明是应用级统计，不计算或猜测 Token 用量。 |

同一绝对时刻的记录若对所选组和周期给出相同的比例及重置时刻（或同样的缺失原因），合并为一条；如果该时刻结果冲突，不根据输入顺序任取其一。同一个快照内出现多个匹配桶，即使显示值相同，也保守标为歧义。比较绝对时间、排序与界线判断都使用 UTC，夏令时回拨后看似相同的两个本地时间不会合并。

**计划重置界线不是实际观测点。** 只有当两次范围内的有效实测之间满足 `前一次采样 < 前一次报告的重置时刻 ≤ 本次采样`，才标注界线，并从本次实测开始新段。若中间本来就有缺日或缺读数，仍可标注被两次实测夹住的计划时刻，但不连接分段。不假定服务器实际于该时刻重置，也不补画一条 100% 读数。只看到余额回升、重置时刻改变、或当前时间经过了重置时刻但没有新实测，都不推算使用量，也不单独标一条重置界线。

`python -m unittest discover -s tests -v` 使用合成历史验证。固定偏移时区用例不需要系统 IANA 时区数据；仅两个 `America/New_York` 的夏令时用例在数据不存在时跳过。Windows 图层、真实 CLI、刷新和超时仍需在本机验收。
