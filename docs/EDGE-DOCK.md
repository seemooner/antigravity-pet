# V0.2 · 贴边策略接入

新增 `edge_dock.py` 与 `tests/test_edge_dock.py`。`EdgeDockPolicy(tracks, clock=..., randint=...)` 只处理行为；`tracks` 可传 `MotionPack.tracks`，`clock()` 返回单调毫秒，`randint(8000, 18000)` 取闭区间。策略在同一个 UI 线程调用，不另开计时器。

| 事件 | 调用 |
|---|---|
| 确认吸附左/右侧、或移到另一侧 | `dock("left")` / `dock("right")` |
| 主界面计时推进、主动探头 | `update()` / `request_peek()` |
| 一次性片段播放完 | `playback_finished(request.sequence)`，用启动该片段时捕获的序号 |
| 起拖、取消、边界或窗口尺寸变化 | `start_drag()` / `cancel()` / `geometry_changed()`，先处理这些，再推进计时或接收完成回调 |
| 素材清单替换 | `set_available_tracks(new_tracks)`；当前侧素材不足就退回 `idle`，不会借用另一侧 |
| 额度框悬停、详情打开或关闭 | `set_quota_active(hovered or details_open)`；`quota_click()` 返回 `True` 只表示可交给窗口开详情，不发出出墙指令 |

调用返回了 `DockRequest` 才向播放器投递一次；`None` 表示不变，`current` 是当前快照，不用于重复开播。阶段顺序：`enter → wait → peek → retract → wait`。`play_enter` 用对应侧 `edge_enter_*` 播入；`hold_docked` 保持入墙轨标定的静候画面。`peek_out` 与 `retract` 都指向同侧 `edge_peek_*`，由窗口根据标定各取自己的片段，**不推定反播**。`desktop_idle` 只表示清理贴边状态并退回桌面姿势；起拖时由窗口优先投递提起动作，不必先播待机。

只给 `play_enter`、`peek_out`、`retract` 送完成事件，静候不需要完成回调。新请求换序号，旧回调被忽略。额度交互期间取消随机排期，退出后若已静候则重新抽取 8–18 秒，不补播；显式探头只在静候立即开始。真窗口上的坐标、贴边帧切点、DPI 和实际额度不在此模块里。

复跑：`python -m unittest discover -s tests -p test_edge_dock.py -v`。
