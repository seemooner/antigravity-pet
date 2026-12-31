"""Actions shared by the desktop menus and pointer shortcuts."""

MOUSE_ACTIONS = {
    "none": "关闭", "chat": "猫娘闲聊", "focus_toggle": "开始 / 暂停 / 继续专注",
    "wardrobe": "星穹衣橱", "companion": "陪伴纪念", "quota": "查看额度",
    "peek": "贴边探头", "next_costume": "切换下一套造型",
}


def focus_stage(controls):
    state = controls.focus_session.state
    return state.generation, state.kind


def trigger(controls, action, *, expected_focus=None):
    if action == "focus_toggle":
        if expected_focus is not None and focus_stage(controls) != expected_focus:
            return
        session = controls.focus_session
        if session.state.kind:
            session.command(session.state.toggle)
        else:
            session.command(session.state.start, "专注", 25)
    elif action == "peek" and controls.pet.dock:
        controls.pet.request_peek()
    elif action == "wardrobe":
        controls.open_wardrobe()
    elif action == "next_costume":
        controls.cycle_costume()
    elif action == "chat":
        controls.open_chat()
    elif action == "quota":
        controls.view_quota()
    elif action == "companion":
        controls.open_companion()
