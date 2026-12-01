import json
import os

import httpx


def notify(payload: dict) -> None:
    """Post diagnosis + proposal to Slack (SLACK_WEBHOOK_URL) or stdout."""
    d, p = payload["diagnosis"], payload["proposal"]
    text = (f"*Likely root cause* ({d['confidence']} confidence, {d['category']}): {d['root_cause']}\n"
            f"*Evidence:* " + "; ".join(d["evidence"][:3]) + "\n"
            + (f"*Proposed fix:* `{p['action']}` on `{p['target']}` - {p['rationale']}\nApprove/reject via POST /incidents/<id>/decision"
               if payload["needs_approval"] else "*No auto-fix.* Manual steps:\n- " + "\n- ".join(p["manual_steps"])))
    url = os.getenv("SLACK_WEBHOOK_URL")
    if url:
        httpx.post(url, json={"text": text}, timeout=10)
    else:
        print("\n" + "=" * 70 + "\n" + text + "\n" + "=" * 70)
