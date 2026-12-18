# 补丁二 · 轻点动作策略接入

**接入点：** `gesture_policy.GesturePolicy(clock=now_ms)`。与同一个
`ActionMachine` 共用返回单调整数毫秒的时钟；一机一实例，均在窗口线程调用。
这是动作请求策略，不合成鼠标事件、不控制 Qt、不访问额度账户、也不加载动画文件。

| 方法 | 调用时机与输出 |
|---|---|
| `on_release(gesture_id, accepted=ok, state=state)` | 按事件顺序提交 `ActionMachine.release(...)` 的实际布尔值，以及紧接着取得的 `update()` 快照。只有已接受且处于 `INTERACTION/PLAYING` 的新 ID 才算轻点；不要用鼠标抬起事件直接计数。 |
| `take_feedback(state, available_tracks)` | 渲染前传当前快照和可加载轨道 ID。匹配的等待请求最多消费一次；返回 `pat`、`happy`、`tail_glance`、`shy`、`idle` 或 `None`。新请求替换未消费的旧请求，旧快照不能领取或删除新请求。 |
| `cancel_feedback()` | 在状态机判定进入抬起或开始拖动时立即调用；待播反馈作废，已经成立的轻点计数保留。已开始播放的动画仍由窗口层停掉，不等旧动画播完再拖。 |
| `request_star_dial(state, available_tracks, manual=...)` | 仅手动且当前确为 `IDLE/IDLE` 才即时返回 `quota`，忙时不排队；后台刷新始终返回 `None`。仅收到 `quota` 时调用 `ActionMachine.play_star_dial(轨道毫秒数)`；贴边时的点击路由仍由窗口层负责。 |

**计数：** 确认释放后开始记时，滚动剔除超过 4000 ms 的记录，恰好 4000 ms
仍算。第三次请求 `shy` 并清空本组。其他轻点按 `pat → happy → tail_glance`
循环；`shy` 不消耗普通轮换位置。达到按住阈值、拖动、落地中重抓、重复 ID 均
不计数。使用当前动作状态机递增的手势 ID，不跨实例复用策略。

**降级：** 请求的轨道不在可用列表时返回 `idle`；有待机轨就回待机，没有就用
待机静态姿势。`None` 表示无请求，不要主动改播；`idle` 不是一次星盘播放。
渲染层使用 `animation_id` 隔离旧回调。策略不改变现有状态机的交互动效时长；
各轨实际播放时长、取消衔接和 DPI 等留给 Windows 接入验证。

**复跑：** 在已应用补丁的 Python 3.12 环境运行
`python -m unittest discover -s tests -p test_gesture_policy.py -v`。
测试使用原有动作状态机、虚拟时钟和合成轨道 ID，不需要真实账户与素材。
