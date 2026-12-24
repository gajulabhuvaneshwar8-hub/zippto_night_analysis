"""
app/analyst_context.py
Typed multi-turn conversational context & deterministic follow-up resolver
for the AI Business Analyst tab.
"""

from __future__ import annotations
from dataclasses import dataclass, field
import re

CITIES = ("Bengaluru", "Mumbai", "Gurugram", "Hyderabad")
CITY_ALIASES = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
    "mumbai": "Mumbai", "bombay": "Mumbai",
    "gurugram": "Gurugram", "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
}
FRESH_TOPIC_MARKERS = (
    "data quality", "waterfall", "cleaning", "audit", "utc", "refund lag",
    "q1", "q2", "q3", "q4", "q5", "q6", "q7", "q8", "q9", "q10", "q11", "q12",
    "forecast", "week 17", "week 18", "week 19", "week 20", "backtest",
    "daytime", "cannibali", "did", "placebo", "consolidat", "4 -> 2", "4→2",
)


@dataclass
class ConversationContext:
    last_intent: str | None = None
    last_city: str | None = None
    last_store: str | None = None
    last_hour_band: str | None = None
    last_experiment_group: str | None = None
    last_metric: str | None = None
    last_scope_mode: str = "full"
    last_sql: str = ""
    last_answer_summary: str = ""
    turns: list[dict] = field(default_factory=list)  # compact list of {q, a, intent, city}

    def record_turn(self, question: str, answer_md: str, intent: str | None, sql: str, city: str | None = None, store: str | None = None) -> None:
        self.last_intent = intent or self.last_intent
        if city is not None:
            self.last_city = city
        if store is not None:
            self.last_store = store
        self.last_sql = sql
        self.last_answer_summary = (answer_md or "").splitlines()[0][:240]
        self.turns.append({
            "q": question[:160],
            "a": self.last_answer_summary,
            "intent": self.last_intent,
            "city": self.last_city,
        })
        if len(self.turns) > 6:
            self.turns = self.turns[-6:]

    def reset(self) -> None:
        self.last_intent = None
        self.last_city = None
        self.last_store = None
        self.last_hour_band = None
        self.last_experiment_group = None
        self.last_metric = None
        self.last_sql = ""
        self.last_answer_summary = ""
        self.turns = []

    def pill_text(self) -> str:
        parts = []
        if self.last_intent:
            parts.append(f"Topic: {self.last_intent.replace('_', ' ').title()}")
        if self.last_city:
            parts.append(f"City: {self.last_city}")
        if self.last_store:
            parts.append(f"Store: {self.last_store}")
        if self.last_experiment_group:
            parts.append(f"Group: {self.last_experiment_group}")
        return " · ".join(parts) if parts else "None (fresh conversation)"

    def compact_history_prompt(self, max_turns: int = 3) -> str:
        if not self.turns:
            return ""
        lines = ["Recent turns (read-only context):"]
        for t in self.turns[-max_turns:]:
            lines.append(f"- User: {t['q']} | Topic: {t['intent']} | City: {t['city'] or 'All'} | Summary: {t['a']}")
        return "\n".join(lines)


def detect_city(text: str) -> str | None:
    tl = (text or "").lower()
    for alias, canonical in CITY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", tl):
            return canonical
    return None


def is_fresh_topic(text: str) -> bool:
    tl = (text or "").lower()
    return any(re.search(rf"\b{re.escape(m)}\b", tl) if len(m) <= 3 else m in tl for m in FRESH_TOPIC_MARKERS)


def resolve_followup(question: str, ctx: ConversationContext | None) -> dict:
    """
    Determine whether `question` is a conversational follow-up to `ctx`.
    Returns dict: { kind, target_intent, city_override, group_override, note }.
      kind in {'fresh', 'city_pivot', 'dimension_drill', 'group_compare', 'assumptions'}
    """
    ql = (question or "").strip().lower()
    explicit_city = detect_city(ql)

    if ctx is None or not ctx.last_intent:
        return {"kind": "fresh", "target_intent": None, "city_override": explicit_city, "group_override": None, "note": ""}

    # Fresh standalone topic always resets stale entity filters
    if is_fresh_topic(ql):
        return {"kind": "fresh", "target_intent": None, "city_override": explicit_city, "group_override": None, "note": "Context reset for new topic."}

    # 1. Assumptions / confidence / methodology follow-up
    if any(p in ql for p in ("assumption", "limitation", "caveat", "how confident", "confidence", "why?", "what could be wrong", "uncertainty")) or ql in ("why", "why?"):
        return {
            "kind": "assumptions",
            "target_intent": ctx.last_intent,
            "city_override": ctx.last_city,
            "group_override": ctx.last_experiment_group,
            "note": f"Follow-up on {ctx.last_intent.replace('_', ' ')}",
        }

    # 2. Dimension drill-down follow-up
    if any(p in ql for p in ("by hour", "hour band", "hourly")):
        return {
            "kind": "dimension_drill",
            "target_intent": "hour_band",
            "city_override": explicit_city or ctx.last_city,
            "group_override": ctx.last_experiment_group,
            "note": f"Drilled down by hour band ({explicit_city or ctx.last_city or 'All cities'})",
        }
    if any(p in ql for p in ("by store", "which store", "store level", "store breakdown")):
        return {
            "kind": "dimension_drill",
            "target_intent": "city_store_profit",
            "city_override": explicit_city or ctx.last_city,
            "group_override": ctx.last_experiment_group,
            "note": f"Drilled down by store ({explicit_city or ctx.last_city or 'All cities'})",
        }
    if any(p in ql for p in ("by week", "weekly trend", "over time")):
        return {
            "kind": "dimension_drill",
            "target_intent": "order_trend_drop",
            "city_override": explicit_city or ctx.last_city,
            "group_override": ctx.last_experiment_group,
            "note": f"Drilled down by week ({explicit_city or ctx.last_city or 'All cities'})",
        }

    # 3. Compare with control / free_delivery
    if any(p in ql for p in ("compare that to control", "vs control", "to control", "compare with control", "what about control")):
        return {
            "kind": "group_compare",
            "target_intent": "order_trend_drop" if ctx.last_intent in ("order_trend_drop", "hour_band") else "waiver_decision",
            "city_override": explicit_city or ctx.last_city,
            "group_override": "control",
            "note": f"Compared to control ({explicit_city or ctx.last_city or 'All cities'})",
        }

    # 4. City pivot ("What about Bengaluru?", "Now Mumbai", "Compare with Gurugram")
    pivot_phrases = ("what about", "how about", "now ", "and in ", "compare with", "for ", "only ")
    if explicit_city and (len(ql.split()) <= 6 or any(p in ql for p in pivot_phrases)):
        return {
            "kind": "city_pivot",
            "target_intent": ctx.last_intent,
            "city_override": explicit_city,
            "group_override": ctx.last_experiment_group,
            "note": f"Carried topic '{ctx.last_intent.replace('_', ' ')}' to {explicit_city}",
        }

    return {"kind": "fresh", "target_intent": None, "city_override": explicit_city, "group_override": None, "note": ""}
