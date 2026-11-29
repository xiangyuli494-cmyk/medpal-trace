"""视频字幕静态校验：五分钟版前 12 条必须与 C9 三分钟主稿同文同时码。

评审 #100 指出：手册要求 00:00–03:00 复用 C9，却继续加载旧的五分钟字幕，
画面与字幕会错位。这里守住：
1. 五分钟前 12 条 == C9（编号/时间码/文本）；
2. 全片编号连续、时间单调、无重叠、结束于 05:00；
3. 03:00–05:00 的五个扩展窗口边界不被字幕跨过。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VIDEO = ROOT / "docs" / "video"
TIME = re.compile(r"^(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})$")


def parse_srt(path: Path) -> list[dict]:
    blocks = [b for b in path.read_text(encoding="utf-8").strip().split("\n\n") if b.strip()]
    items = []
    for block in blocks:
        lines = block.strip().splitlines()
        assert len(lines) >= 3, (path.name, block[:80])
        index = int(lines[0].strip())
        m = TIME.match(lines[1].strip())
        assert m, (path.name, lines[1])
        nums = [int(x) for x in m.groups()]
        start = ((nums[0] * 60 + nums[1]) * 60 + nums[2]) * 1000 + nums[3]
        end = ((nums[4] * 60 + nums[5]) * 60 + nums[6]) * 1000 + nums[7]
        items.append(
            {
                "index": index,
                "start": start,
                "end": end,
                "raw_time": lines[1].strip(),
                "text": "\n".join(lines[2:]).strip(),
            }
        )
    return items


def test_five_minute_prefix_matches_c9():
    c9 = parse_srt(VIDEO / "subtitles-c9-3min.srt")
    five = parse_srt(VIDEO / "subtitles-5min.srt")
    assert len(c9) == 12, len(c9)
    assert len(five) > 12
    for a, b in zip(c9, five, strict=False):
        assert (a["index"], a["raw_time"], a["text"]) == (
            b["index"],
            b["raw_time"],
            b["text"],
        ), f"第 {a['index']} 条与 C9 不一致"


def test_five_minute_timeline_is_valid():
    five = parse_srt(VIDEO / "subtitles-5min.srt")
    assert [x["index"] for x in five] == list(range(1, len(five) + 1))
    prev_end = -1
    for x in five:
        assert x["start"] < x["end"], x
        assert x["start"] >= prev_end, f"第 {x['index']} 条与上一条重叠"
        prev_end = x["end"]
    assert five[-1]["end"] == 300000, five[-1]["raw_time"]


def test_five_minute_windows_are_not_crossed():
    """03:00 起的五个扩展窗口：180/210/240/265/290/300 秒。"""
    five = parse_srt(VIDEO / "subtitles-5min.srt")
    boundaries = [180000, 210000, 240000, 265000, 290000, 300000]
    for b in boundaries:
        assert any(x["start"] == b or x["end"] == b for x in five), b
    for x in five[12:]:
        for b in boundaries[:-1]:
            assert not (x["start"] < b < x["end"]), f"第 {x['index']} 条跨过 {b}ms"
        assert x["start"] >= 180000, x


def test_conflicting_three_minute_subtitles_are_gone():
    assert not (VIDEO / "subtitles-3min.srt").exists(), "旧三分钟字幕不应恢复"
    guide = (VIDEO / "D3-recording-guide.md").read_text(encoding="utf-8")
    for name in ("subtitles-c9-3min.srt", "subtitles-5min.srt"):
        assert name in guide, name
        assert (VIDEO / name).exists(), name
    assert "video-shotlist.md" in guide
    assert (ROOT / "docs" / "video-shotlist.md").exists()
    assert "第 5、8 段" not in guide
    assert "1–10 段" not in guide
    assert "env | grep -i huawei" not in guide