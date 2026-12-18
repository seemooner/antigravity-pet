# 星盘额度卡状态投影（V0.4 离线接口）

`quota_card_state.py` 只把调用方已持有的数据投影为界面状态，不依赖 Qt，
不会读写快照、历史、账户或系统目录，也不会调用刷新服务。

## 输入与输出

```python
from quota_card_state import QuotaSnapshot, project_quota_card

card = project_quota_card(
    refresh_status=state.status,
    latest_success=latest_success,  # QuotaSnapshot 或 None
    selected_group="Claude/GPT",   # None 也允许
    history_groups=("Claude/GPT",),
    history_damaged=False,
    now=now,                      # 调用方提供带时区的 datetime
)
```

- `QuotaSnapshot(updated_at, groups)` 封装最近一次成功数据，复制额度组映射，
  `groups` 的值是 `quota_contract.Bucket` 元组；更新时间必须带时区。
  恢复快照时应使用它原有的成功时间，而非恢复时刻；不要用历史曲线的末点生成快照。
- `QuotaCardState.selected` 是所显示额度组，没有可用组时为 `None`；
  `selected_group` 是其名称或 `None`。 `groups` 按快照里的组顺序排列，
  然后按调用方提供的顺序附上没有当前读数、但有可信历史入口的组，组名不重复。
- `QuotaCardState.source_status` 是所显示内容的来源标签。
  `refresh_status` 则保留全局请求/生命周期状态，可独立显示加载或错误提示。
  `history_damaged` 是独立的历史读取警告，不代表当前快照损坏。
- 每个 `QuotaGroupCard` 包含 `name`、`source_status`、`updated_at`、`age`、
  `buckets`、`primary_bucket` 和 `has_history`。每个 `Bucket` 保留原始
  `window`、`remaining_fraction` 和 `resets_at`，按快照顺序提供所有重置时间。
  主周期优先选第一个 5 小时周期（识别 `5h`、`5-hour`、`5 hours`、`PT5H`、
  `5小时` 等写法），否则选首个周期。没有当前读数时不绘制比例，
  `buckets` 为空，`primary_bucket`、`updated_at` 和 `age` 均为 `None`。
- `age` 是 `now` 与实际成功更新时间相隔的时长，按绝对时间计算；时钟回拨造成
  的负值按零显示。它不会改写更新时间或重置时间，也不预测跨过重置时间后的额度。

投影优先保留明确选中的已知组，即使它只有历史。未知或未指定的组先回退到
有读数的 `Gemini`，再回退到第一个有读数的组。如果没有任何有读数组，则在可信
历史组里优先选 `Gemini`，其次选第一个历史组。组名按原名精确匹配；快照中没有
周期的组不视为有读数。

`history_groups` 只传入读取方确认能打开历史的组名；它们不是额度读数。
历史整体读取失败时传空集合和 `history_damaged=True`。若只有部分记录损坏，
可同时传仍可靠的组名和损坏标记。不会从快照自动推断是否有历史入口。

## 来源状态

| 全局 `refresh_status` | 选中有读数组 | 没有可选组 |
| --- | --- | --- |
| `empty`（初始化，若带快照则视为已恢复） / `restored` | `restored` | `empty` |
| `refreshing` | `refreshing`（仍显示上次成功读数） | `refreshing` |
| `fresh` | `fresh` | `empty` |
| `timeout` | `timeout_retained` | `timeout` |
| `signed_out` / `offline` / `unsupported_response` | `retained` | `empty` |

不管全局刷新状态如何，选中只有历史的组时，其来源为 `history_only`。
以上是显示状态，不是历史写入条件。

## 对接刷新与历史

`quota_contract.QuotaState.refresh(fetch)` 返回 `True` 的**那次刷新事件**
才可以生成新的成功快照并走现有历史提交路径。返回 `False`，例如超时，
不提交历史、不替换成功快照或成功时间。启动恢复、切组、刷新中、窗口开合和
反复重绘都只调用投影，不触发历史提交。尤其不能看到卡片仍显示 `fresh` 就重写历史。

本补丁使用 Python 3.12 标准库及固定时钟/合成数据；不包含 Windows 星盘绘制、
托盘或设置窗口，也未连接实机 Antigravity 验证账号额度。

```bash
python -m unittest discover -s tests -v
```
