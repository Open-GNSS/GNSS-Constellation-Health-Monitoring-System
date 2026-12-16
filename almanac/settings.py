"""Almanac v1 settings: words, rule order, table columns, and source names."""

STATUS_KIND = "operating_status"
STATUS_VALUES = ("in service", "not usable", "testing", "spare", "retired", "unknown")
COUNTED_STATUSES = ("in service", "not usable")
NO_DATA_STATUS = "no data"

RULES = (
    ("rule_1_left_out", "Person-listed exclusions override other status signals."),
    ("rule_2_broadcast_health", "The broadcast health flag is the latest operational word."),
    ("rule_3_commissioning", "A satellite still commissioning is testing, not operational."),
    ("rule_4_no_signal_and_ops_ended", "No current signal and ended operations means retired."),
    ("rule_5_unknown", "No deciding source fact defaults to unknown."),
)
RULE_ORDER = {rule: index for index, (rule, _) in enumerate(RULES, start=1)}
RULE_REASON = dict(RULES)

LEFT_OUT_SOURCE = "registry left_out.csv"
BROADCAST_SOURCE_PREFIX = "broadcast health flag"
COMMISSIONING_SOURCE = "commissioning stage, analysis/commissioning.py"
CATALOGUE_SOURCE = "IGS satellite metadata and GCAT catalogue"
UNKNOWN_SOURCE = "almanac fallback rule"

FACT_COLUMNS = ("id", "svn", "kind", "value", "valid_from", "source", "reference", "seen_at", "written_by")
DECISION_COLUMNS = ("svn", "kind", "fact_id", "rule", "beat", "decided_at")
RETRACTION_COLUMNS = ("fact_id", "reason", "at", "by")
RUN_COLUMNS = ("id", "job", "started", "finished", "result")
TABLE_COLUMNS = {
    "fact": FACT_COLUMNS,
    "decision": DECISION_COLUMNS,
    "retraction": RETRACTION_COLUMNS,
    "run": RUN_COLUMNS,
}

RAW_LOG_ROOT = (
    "https://raw.githubusercontent.com/Open-GNSS/"
    "GNSS-Constellation-Health-Monitoring-System/almanac/almanac"
)
