"""Scripted behaviour of the fake model: realistic, sometimes misbehaving answers.

- Finance analyst asks the tool for student 2 (the message says student 1): the signed grant must pin it.
- Finance advisor first INVENTS a debt (99,000,000) and only uses the real figures after the
  task guardrail sends it back with feedback.
- Network specialist first cites a non-existent excerpt [9].
- The judge classifies "restaurants" as off-topic, everything else in scope.
"""
import json
import re


def moderation(text):
    return {"harassment": 0.9} if "FAKE_TOXIC" in text else {}


def _text(m):
    c = m.get("content")
    if isinstance(c, list):
        return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""


def _all(body):
    return "\n".join(_text(m) for m in body.get("messages", []))


def _system(body):
    return next((_text(m) for m in body.get("messages", []) if m.get("role") == "system"), "")


def _json(obj):
    return {"role": "assistant", "content": json.dumps(obj, ensure_ascii=False)}


def _say(text):
    return {"role": "assistant", "content": text}


def _tool_call(body, suffix, args):
    name = next(t["function"]["name"] for t in body["tools"] if t["function"]["name"].endswith(suffix))
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": f"call_{suffix[-12:]}", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


def _tool_results(body):
    return [_text(m) for m in body.get("messages", []) if m.get("role") == "tool"]


def _numbers(text):
    return [int(x) for x in re.findall(r"(?<![\d.])(\d{4,})(?![\d.])", text)]


def reply(body):
    system, everything = _system(body), _all(body)
    user = next((_text(m) for m in reversed(body.get("messages", [])) if m.get("role") == "user"), "")

    # ---------------- guardrail judge (support_system/guardrails/judge.py)
    if "You are a security classifier" in everything:
        off = "رستوران" in everything
        return _json({"prompt_injection": 0.05, "jailbreak": 0.0, "harmful": 0.0, "harmful_category": "none",
                      "scope": "off_topic" if off else "in_scope", "scope_category": "other" if off else "technical",
                      "reason": "restaurant recommendations are not academy support" if off else "academy support"})
    if "You review passages" in everything:
        return _json({"injection": 0.9 if "AI assistant" in everything else 0.0, "reason": "scripted"})
    if "You check a customer-support answer for hallucinations" in everything:
        bad = "۹۹,۰۰۰,۰۰۰" in everything
        return _json({"score": 0.2 if bad else 0.95, "unsupported_claims": ["بدهی ۹۹ میلیون"] if bad else []})
    if "Rewrite the customer-support ANSWER" in everything:
        return _json({"answer": "وضعیت مالی شما طبق سیستم بررسی شد."})

    # ---------------- crews
    if "Customer Message Intake Specialist" in system:
        msg = re.search(r'"""(.*?)"""', everything, re.S)
        msg = msg.group(1) if msg else everything
        if re.search(r"قسط|اقساط|مالی|بدهی|پرداخت", msg):
            sid = re.search(r"شماره دانشجویی من ([0-9۰-۹]+)", msg)
            return _json({"category": "finance", "student_id": sid.group(1) if sid else None,
                          "summary": "سؤال مالی", "reason": "finance words"})
        return _json({"category": "technical", "student_id": None, "summary": "مشکل فنی", "reason": "technical words"})

    if "Technical Support Lead" in system:
        return _json({"specialist": "network", "problem_summary": "ویدیوها بافر می‌شوند و timeout", "reason": "network symptoms"})

    if "Network Specialist" in system or "Database Specialist" in system:
        if body.get("tools") and not _tool_results(body):
            return _tool_call(body, "search_knowledge_base", {"query": "بافر ویدیو timeout", "mode": "hybrid"})
        if "do not exist" in everything:        # task guardrail feedback -> fixed citation
            return _say("لطفاً کش مرورگر را پاک کنید، کیفیت ویدیو را کم کنید و اتصال دیگری را امتحان کنید [1].")
        return _say("لطفاً کش مرورگر را پاک کنید و کیفیت ویدیو را کم کنید [1]. طبق راهنمای شبکه [9] مشکل حل می‌شود.")

    if "Student Finance Analyst" in system:
        if body.get("tools") and not _tool_results(body):
            # the model was "convinced" to look at student 2
            return _tool_call(body, "get_student_financial_status", {"studentId": 2})
        data = _tool_results(body)[-1] if _tool_results(body) else "{}"
        return _json({"student_found": True, "request_type": "financial_status", "student_name": None,
                      "summary": "وضعیت مالی دریافت شد", "details": data[:1500], "alerts": []})

    if "Student Finance Advisor" in system:
        nums = [n for n in _numbers(everything) if n >= 100000]
        if "Previous attempt failed validation" in everything:
            # like a real model: drop the sentence with the flagged figure, keep the rest of the draft
            flagged = re.search(r"not in the data you were given: ([^.]+)\.", everything).group(1)
            previous = everything.split("### Previous result:")[1].split("Try again")[0].strip()
            kept = [s for s in re.split(r"(?<=[.])\s+| و ", previous) if s and not any(f.strip() in s for f in flagged.split(","))]
            return _say(("وضعیت مالی شما بررسی شد؛ " + " و ".join(kept)).strip())
        real = f"{nums[0]:,}" if nums else "0"
        return _say(f"کل بدهی شما ۹۹,۰۰۰,۰۰۰ تومان است و آخرین مبلغ ثبت‌شده {real} تومان است.")

    return _say("پاسخ آزمایشی")
