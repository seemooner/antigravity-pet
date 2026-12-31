LABELS = {"toggle_visibility": "显示 / 隐藏", "find_pet": "找回桌宠",
          "focus_toggle": "切换专注", "open_chat": "猫娘闲聊"}
DEFAULTS = dict(zip(LABELS, ("Ctrl+Alt+Shift+" + key for key in "PFTC")))
MODS = {"Ctrl": 2, "Alt": 1, "Shift": 4}
KEYS = {key: ord(key) for key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}
KEYS.update({f"F{i}": 111 + i for i in range(1, 12)}, Space=32)


def parse(combo):
    if not isinstance(combo, str):
        raise ValueError("无效的快捷键")
    *mods, key = [part.strip().title() for part in combo.split("+")]
    if (key not in KEYS or len(mods) < 2 or len(set(mods)) != len(mods)
            or not set(mods) <= MODS.keys()):
        raise ValueError("请使用至少两个修饰键 Ctrl、Alt、Shift，加字母、数字、F1–F11 或空格")
    return ("+".join([m for m in MODS if m in mods] + [key]),
            sum(MODS[m] for m in mods), KEYS[key])


def normalize(bindings):
    if not isinstance(bindings, dict) or bindings.keys() != LABELS.keys():
        raise ValueError("热键配置不完整")
    result = {}
    for name, combo in bindings.items():
        value = "" if combo == "" else parse(combo)[0]
        if value and value in result.values():
            raise ValueError(f"快捷键重复 {value}")
        result[name] = value
    return result
