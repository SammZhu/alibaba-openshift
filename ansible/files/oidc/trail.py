"""Project LookupEvents onto fixed labels only. Never emit raw CLI data."""
import json
import subprocess
import sys


def project(event, target):
    if isinstance(event, str):
        event = json.loads(event)
    request = str(event.get("requestId") or event.get("requestID") or "").lower()
    if request != target.lower():
        if str(event.get("eventId")).lower() == target.lower():
            return "event_id_only"
        if event.get("eventName") != "AssumeRoleWithOIDC":
            return "unrelated"
        if not request:
            return "missing_request_id"
        return "different_id_error" if event.get("errorCode") or event.get("errorMessage") else "different_id_no_error_fields"
    if event.get("eventName") != "AssumeRoleWithOIDC":
        return "request_id_other_api"
    result = event.get("responseElements")
    result = result if isinstance(result, dict) else {}
    code = event.get("errorCode") or result.get("Code")
    message = str(event.get("errorMessage") or result.get("Message") or "").lower()
    return {
        "matched": True,
        "expected_error": code == "AuthenticationFail.NoPermission",
        "message_present": bool(message),
        "mentions_sub": "oidc:sub" in message,
        "mentions_provider": "provider" in message,
        "mentions_permission": "permission" in message,
        "detail_present": bool(result.get("AccessDeniedDetail") or event.get("accessDeniedDetail")),
    }


def lookup(profile, region, key, target, start, end):
    args = ["aliyun", "actiontrail", "LookupEvents", "--profile", profile, "--region", region,
            "--secure", "--StartTime", start, "--EndTime", end, "--MaxResults", "50"]
    if key != "Window":
        args.extend(["--LookupAttribute.1.Key", key, "--LookupAttribute.1.Value",
                     target if key == "EventId" else "AssumeRoleWithOIDC"])
    counts, matches, token = {}, [], None
    for _ in range(5):
        call = subprocess.run(args + (["--NextToken", token] if token else []),
                              capture_output=True, timeout=35, check=False)
        if call.returncode:
            raw = call.stderr + call.stdout
            return next((label for label in ("Forbidden", "AccessDenied", "InvalidParameter",
                                             "InvalidRegion", "Endpoint", "Timeout", "NoPermission")
                         if label.encode() in raw), "cli_error")
        page = json.loads(call.stdout)
        if not isinstance(page["Events"], list):
            return "unexpected_schema"
        for event in page["Events"]:
            label = project(event, target)
            if isinstance(label, dict):
                matches.append(label)
            else:
                counts[label] = counts.get(label, 0) + 1
        token = page.get("NextToken")
        if not token:
            return {"complete": True, "counts": counts, "matches": matches}
    return {"complete": False, "counts": counts, "matches": matches}


if __name__ == "__main__":
    try:
        print(json.dumps(lookup(*sys.argv[1:])))
    except Exception:
        print('"lookup_failed"')
