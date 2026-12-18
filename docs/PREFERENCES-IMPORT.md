# V0.4 · 设置迁移预览接口

```python
from preferences_import import preview_preferences

preview = preview_preferences(
    old={"theme": "light", "refresh_minutes": "0", "quota_group": "旧组名"},
    current={"theme": "dark", "always_on_top": True, "random_peek": False,
             "refresh_minutes": 10, "quota_group": "Gemini"},
    available_groups=("Gemini", "Claude/GPT"),
)
assert preview.fields["refresh_minutes"].suggested_value == 0
assert preview.fields["quota_group"].suggested_value == "Gemini"
assert preview.fields["quota_group"].fallback_reason == "unavailable"
```

调用方提供两个已在内存中的平面映射（键为字符串）和一组可选额度组名（如元组或列表，不传单个字符串）。`preview.fields` 按下表顺序列出五个字段，每个字段的 `suggested_value` 是预览值；`fallback_reason` 为 `None` 表示采纳合法旧值。

| 字段 | 接受的旧值 |
| --- | --- |
| `theme` | 字符串 `dark` 或 `light`，区分大小写，不去空格。 |
| `always_on_top` | 布尔值 `True` / `False`，或去除首尾空白且不区分大小写的 `true` / `false` / `1` / `0` 字符串；整数 `1` / `0` 不接受。 |
| `random_peek` | 同上。 |
| `refresh_minutes` | 整数 `0` / `5` / `10` / `15` / `30` 或完全对应的十进制字符串；不接受布尔值、浮点数、前导零、符号或空白。`0` 仅表示手动刷新。 |
| `quota_group` | 非空白的字符串，必须与可选组名完全一致，不改变大小写或空白。 |

- `missing`：旧设置没有该键；`invalid`：旧值类型或取值无效（包括显式 `None`）；`unavailable`：旧额度组名格式合法，但不在可选组里。
- 三种回退都保留调用方提供的当前值，不重新校验或归一化；当前值也缺失时建议值为 `None`，不填默认值。
- `preview.unknown_keys` 是按字典序排列的未知**旧键名**元组。不读取对应值，不引入未知字段；`start_hidden`、窗口位置与尺寸均不在白名单内。
- 预览不修改输入，不读写文件、Qt 设置或账户，也不应用设置。此补丁不接入托盘或 Windows 设置窗口；后续界面可展示建议值和原因，应用操作另行处理。

在交接包根目录用 Python 3.12 运行 `python -m unittest discover -s tests -v`。
