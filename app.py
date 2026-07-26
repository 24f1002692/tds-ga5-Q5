from flask import Flask, request, jsonify
import json
import re

app = Flask(__name__)

def canonicalize(obj):
    """Sort keys, normalize whitespace in strings, drop trace_id at any level."""
    if isinstance(obj, dict):
        return {
            k: canonicalize(v)
            for k, v in sorted(obj.items())
            if k != "trace_id"
        }
    elif isinstance(obj, list):
        return [canonicalize(v) for v in obj]
    elif isinstance(obj, str):
        return re.sub(r"\s+", " ", obj.strip())
    else:
        return obj

def signature(step):
    canon_args = canonicalize(step.get("args", {}))
    return (step["tool"], json.dumps(canon_args, sort_keys=True))

def check_budget(steps, budget_tokens):
    total = sum(s.get("tokens_used", 0) for s in steps)
    if total >= budget_tokens:
        return f"Cumulative tokens_used ({total}) has reached the budget ({budget_tokens})."
    return None

def check_repeat_loop(sigs):
    """Rule 1: same signature 3+ times trailing."""
    n = len(sigs)
    if n < 3:
        return None
    last = sigs[-1]
    count = 1
    i = n - 2
    while i >= 0 and sigs[i] == last:
        count += 1
        i -= 1
    if count >= 3:
        return f"Same tool call ({last[0]}) with identical args repeated {count} times in a row."
    return None

def check_cycle_loop(sigs):
    """Rule 2: trailing 2-step alternating cycle (A,B,A,B,...) of length >= 6."""
    n = len(sigs)
    if n < 6:
        return None
    rev = sigs[::-1]
    even_vals = rev[0::2]  # positions n-1, n-3, n-5, ...
    odd_vals = rev[1::2]   # positions n-2, n-4, n-6, ...

    if not even_vals or not odd_vals:
        return None
    if even_vals[0] == odd_vals[0]:
        return None  # A == B, that's rule 1's territory, not a real 2-cycle

    run_even = 1
    for v in even_vals[1:]:
        if v == even_vals[0]:
            run_even += 1
        else:
            break

    run_odd = 1
    for v in odd_vals[1:]:
        if v == odd_vals[0]:
            run_odd += 1
        else:
            break

    cycle_length = 2 * min(run_even, run_odd)
    if cycle_length >= 6:
        return f"Detected a {cycle_length}-step alternating cycle between '{even_vals[0][0]}' and '{odd_vals[0][0]}'."
    return None

@app.route("/check", methods=["POST"])
def check():
    data = request.get_json(force=True)
    budget_tokens = data["budget_tokens"]
    steps = data.get("steps", [])

    budget_reason = check_budget(steps, budget_tokens)

    sigs = [signature(s) for s in steps]
    loop_reason = check_repeat_loop(sigs) or check_cycle_loop(sigs)

    if budget_reason or loop_reason:
        reasons = [r for r in (budget_reason, loop_reason) if r]
        return jsonify({"decision": "halt", "reason": " ".join(reasons)})

    return jsonify({
        "decision": "continue",
        "reason": "Well under budget; no repeated or cyclic tool-call pattern detected."
    })

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
