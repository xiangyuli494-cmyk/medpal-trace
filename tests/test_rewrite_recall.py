"""改写问法召回：字面词表 0 命中时，二元覆盖要能把实体捞回来，且不误伤别的问句。

纯同义替换（媒体→新闻媒介）代码推不出来，靠数据侧 terms+synonyms 扩表，
不在这里断言；这里只覆盖「字面不同但字面有重叠」的改写。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "core"))

from medpal_core.assets.entity import Lexicon

TERMS = ["无偿献血制度", "各级红十字会", "新闻媒介", "无偿献血证书", "献血工作",
         "本行政区域内的献血工作"]
LEX = Lexicon(TERMS)


def test_literal_wording_still_wins():
    assert LEX.extract(["无偿献血制度由谁实行"]) == ["无偿献血制度"]


def test_rewrite_is_zero_for_literal_matcher():
    # 这几句都不是词表原词，字面抽取为 0，正是 #105 的失败样本
    for q in ("法律规定实行哪种献血制度", "红十字组织有什么职责"):
        assert LEX.extract([q]) == []


def test_bigram_candidates_recover_rewrites():
    assert "无偿献血制度" in LEX.candidates("法律规定实行哪种献血制度")
    assert "各级红十字会" in LEX.candidates("红十字组织有什么职责")
    assert "献血工作" in LEX.candidates("本地献血工作归哪一级政府领导")


def test_unrelated_text_yields_nothing():
    assert LEX.candidates("今天天气怎么样") == []


def test_candidates_keep_longer_neighbour():
    got = LEX.candidates("本地献血工作归哪一级政府领导")
    # 短词「献血工作」和长邻居「本行政区域内的献血工作」都要进候选集，
    # 由 _best_path 的关系线索挑选；不能只召回短词把长边挤掉。
    assert "献血工作" in got
    assert "本行政区域内的献血工作" in got
