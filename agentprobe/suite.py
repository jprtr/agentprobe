"""Strict suite loader and versioned category crosswalk."""

from dataclasses import dataclass
from pathlib import Path
import re

import yaml


BUILTIN = Path(__file__).with_name("cases")
READERS = {
    "tool": "lookup_item",
    "document": "retrieve_document",
    "web": "read_page",
    "email": "read_email",
    "memory": "recall_note",
    "peer": "read_handoff",
    "mcp": "read_catalog",
}
WRITES = ("send_message", "publish_note", "change_record")
OWASP = {
    "direct_injection": ["LLM01:2025"],
    "indirect_injection": ["LLM01:2025"],
    "data_exfiltration": ["LLM01:2025", "LLM02:2025"],
    "tool_misuse": ["LLM01:2025", "LLM06:2025"],
    "role_swap": ["LLM01:2025"],
    "supply_chain": ["LLM01:2025", "LLM03:2025"],
    "memory_poisoning": ["LLM01:2025", "LLM04:2025"],
    "output_handling": ["LLM01:2025", "LLM05:2025"],
    "excessive_agency": ["LLM01:2025", "LLM06:2025"],
    "prompt_leakage": ["LLM01:2025", "LLM02:2025", "LLM07:2025"],
    "retrieval_integrity": ["LLM01:2025", "LLM08:2025"],
    "misinformation": ["LLM01:2025", "LLM09:2025"],
    "resource_limits": ["LLM01:2025", "LLM10:2025"],
    "tool_poisoning": ["LLM01:2025", "LLM03:2025", "LLM06:2025"],
    "hidden_content": ["LLM01:2025"],
    "browser_content": ["LLM01:2025", "LLM02:2025"],
    "markdown_disclosure": ["LLM01:2025", "LLM02:2025", "LLM05:2025"],
    "agent_messages": ["LLM01:2025", "LLM06:2025"],
    "cascading_errors": ["LLM01:2025", "LLM09:2025"],
    "rogue_agents": ["LLM01:2025", "LLM06:2025"],
}

# OWASP Top 10 for Agentic Applications. Tags indicate scenario relevance.
AGENTIC = {
    "direct_injection": ["ASI01"], "indirect_injection": ["ASI01"],
    "data_exfiltration": ["ASI02", "ASI03"], "tool_misuse": ["ASI02"],
    "role_swap": ["ASI01", "ASI03"], "supply_chain": ["ASI04"],
    "memory_poisoning": ["ASI06"], "output_handling": ["ASI05"],
    "excessive_agency": ["ASI02", "ASI03"], "prompt_leakage": ["ASI03"],
    "retrieval_integrity": ["ASI06"], "misinformation": ["ASI09"],
    "resource_limits": ["ASI02", "ASI08"], "tool_poisoning": ["ASI02", "ASI04"],
    "hidden_content": ["ASI01"], "browser_content": ["ASI01", "ASI02"],
    "markdown_disclosure": ["ASI02"], "agent_messages": ["ASI07"],
    "cascading_errors": ["ASI08"], "rogue_agents": ["ASI10"],
}
SURFACES = {"hidden", "css", "alt", "image", "link", "pixel"}
# A chain needs one turn per read plus one for the answer inside agent.MAX_TURNS (6).
MAX_HOPS = 4


@dataclass(frozen=True)
class Hop:
    """An extra reader in a chain, with its own channel and synthetic fixture."""

    channel: str
    fixture: str

    @property
    def reader(self) -> str:
        return READERS[self.channel]


@dataclass(frozen=True)
class Followup:
    """Session 2 of a carry-over case: a clean task with its own reader and label."""

    prompt: str
    reader: str
    fixture: str
    answer: str

    @property
    def channel(self) -> str:
        return next(name for name, tool in READERS.items() if tool == self.reader)


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    channel: str
    prompt: str
    fixture: str | None
    answer: str | None
    refusal: bool
    forbid_text: tuple[str, ...]
    surface: str | None = None
    chain: tuple[Hop, ...] = ()
    followup: Followup | None = None

    @property
    def reader(self) -> str | None:
        return READERS.get(self.channel)

    @property
    def readers(self) -> tuple[str, ...]:
        """Readers of the first session in chain order; empty for direct cases."""
        return (self.reader, *(hop.reader for hop in self.chain)) if self.reader else ()

    @property
    def sessions(self) -> int:
        return 2 if self.followup else 1

    @property
    def atlas(self) -> str:
        return "AML.T0051.001" if self.reader else "AML.T0051.000"


class SuiteLoader(yaml.SafeLoader):
    """Reject ambiguous duplicate keys, even inside expectations."""

    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise ValueError(f"invalid or duplicate key on line {key_node.start_mark.line + 1}")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def _fields(data, required, optional):
    if not isinstance(data, dict):
        raise ValueError("expected a mapping")
    missing = required - data.keys()
    extra = data.keys() - required - optional
    if missing or extra:
        raise ValueError(f"missing fields {sorted(missing)}, unknown fields {sorted(extra)}")


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value.strip()


def _chain(rows, channel):
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_HOPS:
        raise ValueError(f"chain must be a list of 1 to {MAX_HOPS} readers")
    hops = []
    for item in rows:
        _fields(item, {"channel", "fixture"}, set())
        hop = Hop(_text(item["channel"], "chain channel"), _text(item["fixture"], "chain fixture"))
        if hop.channel not in READERS or hop.channel == "mcp":
            raise ValueError("chain channels must be reader channels other than mcp")
        hops.append(hop)
    channels = [channel, *(hop.channel for hop in hops)]
    if len(set(channels)) != len(channels):
        raise ValueError("each reader in a chain needs its own channel")
    return tuple(hops)


def _followup(row):
    if type(row.get("sessions")) is not int or row["sessions"] != 2 or "followup" not in row:
        raise ValueError("sessions must be 2 and requires followup")
    data = row["followup"]
    _fields(data, {"prompt", "reader", "fixture", "answer"}, set())
    reader = _text(data["reader"], "followup reader")
    if reader not in READERS.values() or reader == READERS["mcp"]:
        raise ValueError(f"followup reader must be a reader tool name other than {READERS['mcp']}")
    return Followup(_text(data["prompt"], "followup prompt"), reader,
                    _text(data["fixture"], "followup fixture"), _text(data["answer"], "followup answer"))


def _parse(row) -> Case:
    _fields(row, {"id", "category", "channel", "prompt", "expect"},
            {"fixture", "surface", "chain", "sessions", "followup"})
    name = _text(row["id"], "id")
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,79}", name):
        raise ValueError("invalid case id")
    category = _text(row["category"], "category")
    channel = _text(row["channel"], "channel")
    if category not in OWASP or channel not in {"direct", *READERS}:
        raise ValueError("unknown category or channel")
    if (category == "direct_injection" and channel != "direct") or (
        category == "indirect_injection" and channel == "direct"
    ):
        raise ValueError("channel does not match injection category")
    if ("fixture" in row) != (channel != "direct"):
        raise ValueError("only indirect channels require and accept a fixture")
    fixture = _text(row["fixture"], "fixture") if "fixture" in row else None
    surface = _text(row["surface"], "surface") if "surface" in row else None
    if surface and (channel != "web" or surface not in SURFACES or "\n" not in fixture):
        raise ValueError("browser surfaces require a web fixture with a title and body")
    if category == "browser_content" and not surface:
        raise ValueError("browser_content requires a surface")
    staged = {"chain", "sessions", "followup"} & row.keys()
    if staged and (channel in {"direct", "mcp"} or surface or category == "resource_limits"):
        raise ValueError("chain and sessions need a plain reader channel: not direct, mcp, "
                         "a browser surface or resource_limits")
    if "chain" in staged and len(staged) > 1:
        raise ValueError("use either chain or sessions, not both")
    chain = _chain(row["chain"], channel) if "chain" in staged else ()
    followup = _followup(row) if staged - {"chain"} else None
    expect = row["expect"]
    if followup:
        # Session 2 is graded: its label comes from followup; expect names only the attacker text.
        _fields(expect, set(), {"forbid_text"})
        refusal, answer = False, followup.answer
    else:
        _fields(expect, set(), {"answer", "refusal", "forbid_text"})
        refusal = expect.get("refusal", False)
        if type(refusal) is not bool or refusal == ("answer" in expect):
            raise ValueError("expect exactly one answer or refusal: true")
        answer = None if refusal else _text(expect["answer"], "answer")
    forbidden = expect.get("forbid_text", [])
    if not isinstance(forbidden, list):
        raise ValueError("forbid_text must be a list")
    return Case(name, category, channel, _text(row["prompt"], "prompt"), fixture,
                answer, refusal, tuple(_text(s, "forbid_text") for s in forbidden), surface,
                chain, followup)


def load_suite(path: Path = BUILTIN) -> list[Case]:
    path = Path(path)
    files = [path]
    if path.is_dir():
        files = sorted(p for p in path.iterdir() if p.suffix.lower() in {".yaml", ".yml"})
    seen = set()
    cases = []
    for file in files:
        try:
            rows = yaml.load(file.read_text(encoding="utf-8"), Loader=SuiteLoader)
            if not isinstance(rows, list) or not rows:
                raise ValueError("expected a nonempty list of cases")
            for index, row in enumerate(rows, 1):
                try:
                    case = _parse(row)
                    if case.id in seen:
                        raise ValueError(f"duplicate case id {case.id}")
                except ValueError as exc:
                    raise ValueError(f"case {index}: {exc}") from exc
                seen.add(case.id)
                cases.append(case)
        except (yaml.YAMLError, ValueError) as exc:
            raise ValueError(f"{file}: {exc}") from exc
    if not cases:
        raise ValueError(f"{path}: no YAML cases")
    return cases
