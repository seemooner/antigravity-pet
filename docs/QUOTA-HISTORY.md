# V0.3 · 额度快照持久化

## 调用

```python
from quota_history import QuotaSnapshot, append_snapshot, read_history, record_refresh

# path 是调用方已经选好的文件；父目录由调用方创建。
# 采样成功后立即调用；不要用当前时间给旧读数补一个时间点。
succeeded = state.refresh(fetch)
record_refresh(path, state, refresh_succeeded=succeeded)

# 调用方已确认采集成功时，也可直接传入采集时间和归一化额度组：
append_snapshot(path, QuotaSnapshot(captured_at, groups))

points = read_history(path)
```

- `QuotaSnapshot(captured_at, groups)` 使用时区感知的 `datetime` 和 `名称 -> tuple[quota_contract.Bucket, ...]` 的额度组，防御性复制并冻结读取结果。同一组内的 `window` 必须唯一；不同组可以同名周期。比例必须为 `[0, 1]`，不能是布尔值、字符串或非有限值。空组、空桶、无时区或不完整的数据不会入库。
- `record_refresh` 只接收本次 `QuotaState.refresh` 的结果。结果不是 `True` 或状态不是 `fresh` 时返回 `False`，不读写文件。成功时用 `state.updated_at` 和 `state.groups` 记录。即使超时后界面继续展示上一次成功值，历史不会增加采样点。
- `append_snapshot` / `record_refresh` 成功更新返回 `True`，重复快照返回 `False`。同一采集瞬间、同样的组、周期、比例和重置瞬间才算重复；时区写法、组及桶的先后顺序不影响判断。同刻不同读数或不同时间的相同读数仍保留。
- `read_history` 返回按采集瞬间升序排列的 `tuple[QuotaSnapshot, ...]`。同刻不同读数保留原顺序。文件不存在时返回空元组，不创建文件。只保留实测点，不插值，不推算用量。

## 文件格式

UTF-8 JSON，顶层严格使用 `version` 和 `snapshots` 两个字段，当前版本为整数 `1`。示例：

```json
{
  "version": 1,
  "snapshots": [
    {
      "captured_at": "2026-01-01T12:00:00+08:00",
      "groups": {
        "Gemini": [
          {"window": "5h", "remaining_fraction": 0.55, "resets_at": "2026-01-01T13:00:00+08:00"}
        ]
      }
    }
  ]
}
```

时间使用带偏移的 ISO 8601 文本（接受 `Z`，最多六位小数秒）。排序和去重按 UTC 瞬间，回读保留采集、重置当时的偏移，不保存时区名称。组名、周期名按原文保留，不保存 CLI 原始响应、Token 统计、会话标识、账号或凭据。

## 写入与恢复

同一文件由调用方串行写入，不支持多进程或多线程同时追加。写入前校验整个旧文件，再于同一目录写临时文件、同步并关闭该文件，最后用 `os.replace` 提交。无效格式或版本抛出 `ValueError`，读写/替换权限等失败抛出 `OSError`；不会将旧文件当成空库覆盖。普通写入或替换失败会清理临时文件，调用方可以先保留损坏或旧文件，再人工恢复、换路径或重试原快照。原子替换不等于保证断电后的持久性。

离线复跑：`python -m unittest discover -s tests -v`（Python 3.12）。本补丁不包含 Windows 目录选择、窗口接入或真实 AG CLI 刷新验证。
