from pathlib import Path
import json,csv,sys
root=Path(sys.argv[1])
out=root/"acceptance"
rows=json.loads((out/"sweep.json").read_text())["rows"]
styles=dict(original="星穹礼服",rainbow="虹彩气球",carbon="黑钻 Carbon",volt="紫电工坊",soda="晴空汽水")
def memory(style):
    data=list(csv.DictReader((out/f"{style}.csv").open(encoding="utf-8-sig")))
    return " / ".join(str(max(float(row[k]) for row in data)) for k in ("rssMiB","privateMiB"))
report=["# 星穹衣橱 V1.9 RC1 本机验收","", "Windows 独立安装版 1.9.0-local，隔离配置与模拟额度。安装目录和日用版本分开。程序未签名，仅供个人非商用验证。","",
"单元测试 282 项通过。ZIP 855 项回读校验及安装程序 848 项文件校验通过。","","## 动作和播放性能","",
"五套各 23 条轨道。通过安装版窗口逐帧绘制并核对呈现帧，链接为每条轨道的中间帧截图。全动作遍历采用加速播放，表内帧率使用正常速度额度动画，每屏每套采样 4 秒。内存每 250 毫秒采样，列出工作集与私有提交峰值，单位 MiB。","","| 造型 | 绘制帧数 | 150% FPS | 125% FPS | 较高 P95 帧间隔 ms | 播放内存 | 拖动次数 | 最大偏差 px |","|---|---:|---:|---:|---:|---:|---:|---:|"]
for key,label in styles.items():
    subset=[r for r in rows if r["costume"]==key]
    assert len(set(r["action"] for r in subset))==23 and sum(r["frames"] for r in subset)==2924
    data=json.loads((out/f"{key}.json").read_text())["screens"]
    fps={s["dpr"]:s["fps"] for s in data}
    folder=root/"dual"/key
    drags=[json.loads(x) for x in (folder/"cross.jsonl").read_text().splitlines()]
    assert len(drags)==8 and max(d["error_px"] for d in drags)<=2
    assert json.loads((folder/"diagnostics.jsonl").read_text().splitlines()[-1])["code"]==0
    report.append(f"| [{label}](acceptance/{key}-actions.png) | 2924 | {fps[1.5]:.2f} | {fps[1.25]:.2f} | {max(s['p95_ms'] for s in data):.2f} | {memory(key)} | {len(drags)} | {max(d['error_px'] for d in drags)} |")
report.extend(["",f"全动作连续换装遍历期间的内存峰值为 {memory('sweep')} MiB。该检查无法排除长时间运行后的内存增长。","","主屏 2520×1680，副屏 2560×1440。每套执行 6 次往返方向的跨屏拖动与 2 次接缝附近释放，核对窗口大小、鼠标按下和释放配对、误贴边。","","[逐帧统计](acceptance/sweep.json) · [跨屏原始记录](dual/)"])
(root/"RC1.md").write_text("\n".join(report),"utf8")
