"""Handwritten examples only. This provider never starts Codex or reads user data."""
import uuid

SAMPLE = [
    ("为试饮页面整理内容", "春山茶铺", "2026-12-18", False,
     ["把茶叶按产地分类，配上冲泡时间。", "网页首屏保留一张茶园照片，下面放三款试饮装。"]),
    ("移动端商品详情", "一盏茶", "2026-12-15", False,
     ["优化茶叶网页在手机上的排版，价格和规格放在同一行。"]),
    ("修改课程作业的说明", "网页设计", "2026-12-09", True,
     ["网页主题改为四季茶园。", "已补充茶叶的采摘季节，以及每种茶的风味描述。"]),
    ("给首页增加筛选项", "山间小店", "2026-11-21", False,
     ["在网页列表加上茶叶品类筛选，可以多选。"]),
    ("完善商品搜索", "茶叶图鉴", "2026-10-28", False,
     ["网页的搜索框要支持中文和 English，输入 oolong 也能找到乌龙茶。"]),
    ("秋日市集的海报", "设计练习", "2026-09-18", False,
     ["换成暖灰背景，配一张茶叶的线稿。"]),
]


class Demo:
    def __init__(self, work):
        self.rows = [dict(id=str(uuid.UUID(int=i+1)), title=t, project=p, date=d,
                          archived=a, version="1", messages=messages)
                     for i,(t,p,d,a,messages) in enumerate(SAMPLE)]

    def __enter__(self): return self
    def __exit__(self, *exc): pass
    def account(self): return "0"*64
    def catalog(self): return self.rows
    def messages(self, row): return row["messages"]
    def allowed(self, id): return any(row["id"] == id for row in self.rows)

