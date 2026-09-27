"""Every stable code the toolkit reports, by kind, and the table docs/format.md renders from them."""

from . import envelope, parser, payloads

CODES_START = "<!-- error-codes:start (scripts/render_doc_tables.py) -->"
CODES_END = "<!-- error-codes:end -->"
CODE_KINDS = (("input", parser.EXIT_CODE, parser.RULES),
              ("configuration", parser.EXIT_CODE, envelope.CONFIG_RULES),
              ("envelope finding", envelope.FINDING_EXIT_CODE, envelope.FINDING_RULES),
              ("sample finding", payloads.FINDING_EXIT_CODE, payloads.SAMPLE_RULES))


def render_codes():
    """The error-code table of docs/format.md, markers included."""
    lines = [CODES_START, "", "| Code | Kind | Exit | Rule |", "|---|---|---|---|"]
    for kind, exit_code, rules in CODE_KINDS:
        lines += [f"| `{code}` | {kind} | {exit_code} | {rule} |" for code, rule in rules.items()]
    lines += ["", CODES_END]
    return "\n".join(lines)
