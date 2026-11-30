"""Human-in-the-loop step for instructor dismissal requests.

An AI agent is never allowed to decide on dismissing an instructor.
The flow pauses here and a human reviewer (e.g. the education manager)
takes the final decision.

For now the reviewer answers in the console. When the frontend is added,
replace `console_reviewer` with a function that waits for the decision
from the UI / API and pass it to `SupportFlow(reviewer=...)`.
"""

from typing import Callable

from support_system.models import ComplaintAssessment, HumanDecision

Reviewer = Callable[[str, ComplaintAssessment], HumanDecision]

_CHOICES = {"1": "approve", "2": "reject", "3": "investigate"}


def console_reviewer(message: str, assessment: ComplaintAssessment) -> HumanDecision:
    print("\n" + "=" * 70)
    print("  HUMAN REVIEW REQUIRED - instructor dismissal request")
    print("=" * 70)
    print(f"Student message:\n  {message}\n")
    print(f"Severity      : {assessment.severity}")
    print(f"Summary       : {assessment.summary}")
    print("Key points    :")
    for point in assessment.key_points:
        print(f"  - {point}")
    print(f"AI suggestion : {assessment.recommendation}")
    print("-" * 70)
    print("  1) approve     - remove/replace the instructor")
    print("  2) reject      - keep the instructor")
    print("  3) investigate - open a formal investigation first")

    choice = ""
    while choice not in _CHOICES:
        choice = input("Your decision [1/2/3]: ").strip()

    reviewer = input("Your name: ").strip() or "unknown"
    notes = input("Notes for the student (optional): ").strip()
    print("=" * 70 + "\n")
    return signed_decision(HumanDecision(decision=_CHOICES[choice], reviewer=reviewer, notes=notes), assessment)


def signed_decision(decision: HumanDecision, assessment: ComplaintAssessment) -> HumanDecision:
    """Sign the decision where the human gave it (RSA-PSS, guardrails/agency)."""
    from support_system.guardrails import ensure_session
    from support_system.guardrails.agency import sign_decision

    run_id = ensure_session().run_id
    signature = sign_decision(run_id, decision.model_dump(exclude={"signature"}), assessment.model_dump(mode="json"))
    return decision.model_copy(update={"signature": signature})
