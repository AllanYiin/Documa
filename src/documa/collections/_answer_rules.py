"""Local bilingual terms, explicit relations and bounded quantity operations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, localcontext

# Only alternate terms, never a mapping from a question or a document to its answer.
_TERMS = (
    (
        "nominal relative dielectric permittivity εr",
        "nominal relative permittivity εr",
        "nominal relative dielectric permittivity",
        "nominal relative permittivity",
        "標稱相對介電常數",
        "標稱相對電容率",
        "标称相对介电常数",
    ),
    ("nominal loss tangent tgδ", "nominal loss tangent", "標稱損耗正切", "標稱損耗角正切", "标称损耗角正切"),
    ("thickness tcu", "銅層厚度", "銅箔厚度", "铜层厚度", "copper thickness"),
    ("voltage_out", "output voltage", "輸出電壓", "输出电压"),
    ("input voltage", "輸入電壓", "输入电压"),
    ("rated voltage", "額定電壓", "额定电压", "電壓額定值"),
    ("duty cycle", "佔空比", "占空比", "工作週期比"),
    ("max attempts", "maximum attempts", "最大嘗試次數", "最多嘗試次數", "最大尝试次数"),
    ("success rate", "成功率"),
    ("thickness of the metal layer", "metal layer thickness", "金屬層厚度", "金属层厚度"),
    ("surface current density of the external source", "外部源的表面電流密度", "外部源表面電流密度"),
    ("unity-gain frequency", "單位增益頻率", "单位增益频率"),
    ("differential-mode gain", "差模增益"),
    ("common-mode gain", "共模增益"),
    ("output sequence", "輸出序列", "输出序列"),
    ("legalized routing algorithm", "合法化佈線演算法", "合法化布線算法", "合法化布线算法"),
    ("printed circuit board", "印刷電路板", "印制电路板"),
    ("electronic design automation", "電子設計自動化", "电子设计自动化"),
    ("machine learning", "機器學習", "机器学习"),
    ("genetic algorithm", "基因演算法", "遺傳演算法", "遗传算法"),
    ("fast fourier transform", "快速傅立葉轉換", "快速傅里叶变换"),
    ("mismatch of arrival times", "arrival time mismatch", "到達時間不同", "到達時間不一致", "到达时间不同"),
    ("same physical wire length", "equal wire length", "等長走線", "走線等長", "等长走线"),
)


def clean(term):
    return " ".join(term.split()).strip()


class Lexicon:
    """Each synonym belongs to one set. Unknown names and symbols stay case-sensitive."""

    def __init__(self, extra=()):
        self.names = {}
        self.groups = {}
        for group in (*_TERMS, *extra):
            if isinstance(group, str) or len(group) < 2:
                raise ValueError("Expected groups of equivalent terms")
            canonical = clean(group[0])
            for name in group:
                alias = self._normalize(name)
                if not alias or self.names.setdefault(alias, canonical) != canonical:
                    raise ValueError(f"Empty or ambiguous term: {name}")
            self.groups[canonical] = tuple(dict.fromkeys((*self.groups.get(canonical, ()), *group)))

    @staticmethod
    def _normalize(name):
        # Preserve variable case (e.g. εr vs εR) even within a translated field.
        return " ".join(s.casefold() if s.isascii() and len(s) > 2 else s for s in name.split())

    def key(self, name):
        if name in self.names:
            return self.names[name]
        term = clean(name)
        return self.names.get(self._normalize(term), term)

    def alternatives(self, key):
        return self.groups.get(key, (key,))


DEFAULT = Lexicon()
_UNIT = r"(?:[kµμunmcdMGT]?(?:V|A|W|Hz|Ω|F|H|m|s|g|L|Pa|J|N)|%|°C|dB|min|h|days?)"
_SCALAR = r"[+-]?\d{1,24}(?:\.\d{1,24})?(?:[eE][+-]?\d{1,2})?"
NUMBER = rf"{_SCALAR}(?: ?{_UNIT})?"
_VALUE = re.compile(rf"({_SCALAR})\s*({_UNIT})?")
_PREFIX = {"G": 9, "T": 12, "M": 6, "k": 3, "d": -1, "c": -2, "m": -3, "µ": -6, "μ": -6, "u": -6, "n": -9}
_OP = {
    "大於": ">",
    "高於": ">",
    "超過": ">",
    "above": ">",
    "greater than": ">",
    "小於": "<",
    "低於": "<",
    "below": "<",
    "less than": "<",
    "至少": ">=",
    "at least": ">=",
    "至多": "<=",
    "at most": "<=",
}
_SUBJECT = r"(?:FR-?\d+[A-Za-z]?|[A-Z]{2,6}-?\d{1,6})"
_MATERIAL = re.compile(rf"(?<![\w-])({_SUBJECT})\s*(?:dielectric|substrate|介電層|基板)\s*$")
_TEST = re.compile(r"\btest (?:structure|board|sample)\b|測試板|测试板", re.I)


def material(raw, offset):
    opening = raw.rfind("(", 0, offset)
    if opening < 0 or ")" in raw[opening:offset]:
        return "", False
    prefix = raw[:opening]
    match = _MATERIAL.search(prefix)
    if not match:
        return "", False
    return match[1].replace("-", ""), bool(_TEST.search(prefix))


@dataclass(frozen=True, slots=True)
class Plan:
    kind: str
    key: str
    subject: str = ""
    test: bool = False
    op: str = ""
    operand: str = ""
    condition: str = ""


def _numeric(name, lex, op="", operand=""):
    if not any(char.isdigit() for char in name):
        return Plan("number", lex.key(name), op=op, operand=operand)
    match = re.fullmatch(rf"(?:(測試板|测试板|test board)\s*)?({_SUBJECT})\s*(?:的|\s)\s*(.+)", name)
    if match:
        return Plan("number", lex.key(match[3]), match[2].replace("-", ""), bool(match[1]), op, operand)
    return Plan("number", lex.key(name), op=op, operand=operand)


# Anchored question forms preserve unmatched qualifiers, including temperature and version.
_FORMS = [
    ("upstream", r"(?i:what is the upstream cause of )(.+)"),
    ("upstream", r"(.+?)的上游原因(?:為何|是什麼)"),
    ("expansion", r"([A-Z]{2,8})\s*(?:的)?(?:英文)?(?:全名|全稱|全称|完整名稱)(?:是什麼|是什么|為何|为何)?"),
    ("expansion", r"([A-Z]{2,8})\s*(?:代表什麼|代表什么|是什麼的縮寫)"),
    (
        "expansion",
        r"(?i:what does|expand|what is the full (?:name|form) of) ([A-Z]{2,8})(?: (?i:stand for))?",
    ),
    ("short", r"(.+?)\s*的(?:英文)?(?:縮寫|缩写)(?:是什麼|為何|是什么)"),
    ("short", r"(?i:what is the (?:abbreviation|acronym) for) (.+)"),
    ("symbol", r"(?:用|以)哪個符號(?:表示|代表)(.+)"),
    ("symbol", r"(.+?)(?:用什麼符號表示|的符號(?:為何|是什麼)|的符号是什么)"),
    ("symbol", r"(?i:(?:which|what) symbol (?:denotes|represents|is used for) (?:the )?)(.+)"),
    ("method", r"(?:提出的)?(.+?)(?:以(?:哪種|何種)(?:規劃)?方法為基礎|是基於什麼方法|採用哪種方法)"),
    ("method", r"(?i:what is the (?:proposed )?)(.+?)(?i: based on)"),
    ("number", r"(.+?)\s*(?:的值|的數值)?(?:是多少|為多少|為何|是多少呢|是多少啊|为多少)"),
    ("number", r"(?i:what is |what's |give me |how much is )(?:the )?(?:value of )?(.+)"),
]
_SIMPLE = [(k, re.compile(p)) for k, p in _FORMS if k not in ("number", "upstream")]
_COMPLEX = [(k, re.compile(p)) for k, p in _FORMS if k in ("number", "upstream")]


_PREFIX_Q = re.compile(r"^(?:請問|请问|這篇|文中|論文中|論文)\s*")
_COMPARE_ZH = re.compile(rf"(.+?)\s*(?:是否|有沒有)({'|'.join(_OP)})\s*({NUMBER})")
_COMPARE_EN = re.compile(rf"(?i:is (?:the )?)(.+?) ({'|'.join(_OP)}) ({NUMBER})")
_CONVERT_ZH = re.compile(rf"(.+?)\s*(?:換算成|换算成|轉成)\s*({_UNIT})\s*(?:是多少|為多少)?")
_CONVERT_EN = re.compile(rf"(?i:convert |what is (?:the )?)(.+?) (?:in|to) ({_UNIT})")
_VALUE_Q = re.compile(r"(.+?)\s*(?:的值|的數值)?(?:是多少|為多少|为多少)")


def plan(question, lex=DEFAULT):
    q = _PREFIX_Q.sub("", question.strip().rstrip("？?"))
    q = clean(q)
    if len(q) > 240:
        return None
    # Dispatch by form before trying the less frequent reasoning grammars.
    if (
        q.endswith(("是多少", "為多少", "为多少"))
        and not q.endswith("差值是多少")
        and not any(word in q for word in ("換算成", "换算成", "轉成"))
    ):
        match = _VALUE_Q.fullmatch(q)
        if match:
            return _numeric(match[1], lex)
    for kind, pattern in _SIMPLE:
        match = pattern.fullmatch(q)
        if match:
            return Plan(kind, lex.key(match[1]))
    if q.startswith(("請列出", "請提供", "請告訴我")):
        return _numeric(q[3:] if not q.startswith("請告訴我") else q[4:], lex)
    match = re.fullmatch(r"(?i:how (?:large|high|long|heavy) is (?:the )?|report (?:the )?)(.+)", q)
    if match:
        return _numeric(match[1], lex)
    match = re.fullmatch(r"(.+?)(?:與|和)(.+?)(?:相差多少|的差值是多少)", q)
    if not match:
        match = re.fullmatch(r"(?i:what is the (?:absolute )?difference between )(.+?) and (.+)", q)
    if match:
        return Plan("number", lex.key(match[1]), op="difference", operand=lex.key(match[2]))
    match = re.fullmatch(r"(?:為什麼|为何|為何)(.+?)的(.+?)(?:仍可能|仍會|會|可能)(不同|不一致)", q)
    if match:
        return Plan("cause", lex.key(match[2] + match[3]), condition=lex.key(match[1]))
    match = re.fullmatch(
        r"(?i:why (?:is there |does )?(?:a )?)(.+?)(?: occur)? (?:even )?with (?:the )?(.+)", q
    )
    if match:
        return Plan("cause", lex.key(match[1]), condition=lex.key(match[2]))
    match = re.fullmatch(
        r"(?i:what causes |what is the cause of )(.+)|(?:什麼導致|什么导致)(.+)|(.+?)的原因是什麼", q
    )
    if match:
        return Plan("cause", lex.key(next(s for s in match.groups() if s)))
    match = _COMPARE_ZH.fullmatch(q)
    if not match:
        match = _COMPARE_EN.fullmatch(q)
    if match:
        return _numeric(match[1], lex, _OP[match[2]], match[3])
    match = _CONVERT_ZH.fullmatch(q)
    if not match:
        match = _CONVERT_EN.fullmatch(q)
    if match:
        return _numeric(match[1], lex, "convert", match[2])
    for kind, pattern in _COMPLEX:
        match = pattern.fullmatch(q)
        if match:
            if kind == "number":
                return _numeric(match[1], lex)
            return Plan(kind, lex.key(match[1]))
    return None


def _unit(unit):
    if (
        len(unit) > 1
        and unit[0] in _PREFIX
        and unit[1:] in ("V", "A", "W", "Hz", "Ω", "F", "H", "m", "s", "g", "L", "Pa", "J", "N")
    ):
        return unit[1:], _PREFIX[unit[0]]
    return unit, 0


def calculate(value, op, operand):
    """Only exact base-10 scaling. Never infer a missing unit or a tolerance."""
    source = _VALUE.fullmatch(value)
    target = None if op == "convert" else _VALUE.fullmatch(operand)
    if not source or (op != "convert" and not target):
        return None
    base, exponent = _unit(source[2] or "")
    dest, scale = _unit(operand if op == "convert" else target[2] or "")
    if base != dest:
        return None
    with localcontext() as ctx:
        ctx.prec = 64
        a = Decimal(source[1]).scaleb(exponent - scale)
        if op == "convert":
            return f"{format(a.normalize(), 'f')} {operand}"
        b = Decimal(target[1])
        if op == "difference":
            if base in ("", "%", "°C", "dB"):
                return None
            ctx.prec = 300
            return f"{format(abs(a - b).normalize(), 'f')} {target[2]}"
        flag = {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
        return "是" if flag else "否"
