"""Excessive agency: RSA-2048 signed tool grants, argument policy, signed audit log."""

from support_system.guardrails.agency.authorizer import (  # noqa: F401
    install_tool_hooks,
    issue_grant,
    sign_decision,
    tool_grant,
    verify_decision,
)
