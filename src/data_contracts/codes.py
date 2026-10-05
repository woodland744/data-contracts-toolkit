"""Every stable code the toolkit reports, by kind, and the table docs/format.md renders from them."""

from . import compatibility, envelope, parser, payloads, policies, results

CODES_START = "<!-- error-codes:start (scripts/render_doc_tables.py) -->"
CODES_END = "<!-- error-codes:end -->"
def _sample_exit(code):
    return envelope.FINDING_EXIT_CODE if code in payloads.INVALID_CODES else envelope.REVIEW_EXIT_CODE


# (kind, rules, exit code of a code); "-" for a finding that never changes the decision
CODE_KINDS = (
    ("input", parser.RULES, lambda code: parser.EXIT_CODE),
    ("configuration", envelope.CONFIG_RULES, lambda code: parser.EXIT_CODE),
    ("envelope finding", envelope.FINDING_RULES, lambda code: envelope.FINDING_EXIT_CODE),
    ("sample finding", payloads.SAMPLE_RULES, _sample_exit),
    ("compatibility finding", compatibility.COMPAT_RULES,
     lambda code: compatibility.EXIT_CODES.get(compatibility.SEVERITY[code], "-")),
    ("metadata finding", policies.POLICY_RULES,
     lambda code: compatibility.EXIT_CODES.get(policies.SEVERITY[code], "-")),
    ("run", results.RUN_RULES, lambda code: parser.EXIT_CODE),
)


def render_codes():
    """The error-code table of docs/format.md, markers included."""
    lines = [CODES_START, "", "| Code | Kind | Exit | Rule |", "|---|---|---|---|"]
    for kind, rules, exit_code in CODE_KINDS:
        lines += [f"| `{code}` | {kind} | {exit_code(code)} | {rule} |" for code, rule in rules.items()]
    lines += ["", CODES_END]
    return "\n".join(lines)
