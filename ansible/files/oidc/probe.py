"""One in-pod assertion. Never render SDK responses, exception messages or tokens."""
import contextlib
import logging
import os
import re
import sys
from pathlib import Path

if __name__ != "__main__":
    from alibabacloud_sts20150401.client import Client
    from alibabacloud_sts20150401.models import AssumeRoleWithOIDCRequest
    from alibabacloud_tea_openapi.utils_models import Config

DENIALS = {"AccessDenied", "NoPermission", "Forbidden.RAM"}
# Preserve case and punctuation of structured service identifiers. Never parse
# exception text, response bodies, headers or URLs to recover missing fields.
CODE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[._-][A-Za-z0-9]+)*")
SENSITIVE = re.compile(r"(?i)(?:^|[._-])(?:eyJ|e30|LTAI|STS[.]|CAIS|AKIA|ASIA|Bearer)")
REQUEST = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
STATUS = re.compile(r"[1-5][0-9]{2}")
MISSING = "unavailable"


def field(exc, data, *names):
    for source in (exc, data):
        for name in names:
            value = source.get(name) if isinstance(source, dict) else getattr(source, name, None)
            if value is not None and value not in ("", "None"):
                return value
    return None


def diagnostic(state, exc, protected=()):
    data = getattr(exc, "data", None)
    data = data if isinstance(data, dict) else {}

    # Guard against a diagnostic field echoing credentials, even if an opaque
    # secret also happens to match the identifier grammar.
    excluded = [item for item in protected if isinstance(item, str) and item]
    for source in (data, data.get("Credentials"), data.get("credentials")):
        if isinstance(source, dict):
            for name, value in source.items():
                if isinstance(name, str) and name.lower().replace("_", "") in (
                        "accesskeyid", "accesskeysecret", "securitytoken", "oidctoken", "bearertoken"):
                    if isinstance(value, str) and value:
                        excluded.append(value)

    def safe(value, pattern):
        return (isinstance(value, str) and len(value) <= 96 and pattern.fullmatch(value)
                and not any(secret in value for secret in excluded))

    code = field(exc, data, "code", "Code")
    if code is None:
        code = "Unknown"
        for kind in (TimeoutError, ConnectionError, FileNotFoundError, PermissionError,
                     ImportError, KeyError, AttributeError, TypeError, ValueError, OSError):
            if isinstance(exc, kind):
                code = kind.__name__
                break
    elif not safe(code, CODE) or SENSITIVE.search(code):
        code = "Redacted"
    status = field(exc, data, "status_code", "statusCode", "StatusCode")
    if status is None:
        status = state.get("status")
    if type(status) is int:
        status = str(status)
    if not safe(status, STATUS):
        status = MISSING
    request = field(exc, data, "request_id", "RequestId", "requestId") or state.get("request")
    if not safe(request, REQUEST):
        request = MISSING
    return f"stage={state['stage']} code={code} http_status={status} RequestId={request}"


def probe(state=None, protected=None):
    protected = [] if protected is None else protected
    state = {} if state is None else state
    state["stage"] = "config"
    env = os.environ
    arn = env["ALIBABA_CLOUD_ROLE_ARN"]
    account = arn.split(":")[3]
    role = arn.split("/")[1]
    session = "p1-" + env["PROBE_SA"]
    target = dict(endpoint=env["PROBE_STS_ENDPOINT"], region_id=env["PROBE_STS_REGION"], protocol="HTTPS")
    state["stage"] = "token"
    token = Path(env["ALIBABA_CLOUD_OIDC_TOKEN_FILE"]).read_text().strip()
    if not token:
        raise ValueError()
    protected.append(token)
    state["stage"] = "request"
    request = AssumeRoleWithOIDCRequest(
        oidctoken=token, oidcprovider_arn=env["ALIBABA_CLOUD_OIDC_PROVIDER_ARN"],
        role_arn=arn, role_session_name=session, duration_seconds=900,
    )
    state["stage"] = "sts_client"
    sts = Client(Config(**target))
    state["stage"] = "AssumeRoleWithOIDC"
    try:
        grant = sts.assume_role_with_oidc(request)
    except Exception as exc:
        code = getattr(exc, "code", None)
        not_trusted = code == "NoPermission.NotTrusted" and getattr(exc, "status_code", None) == 403
        if env["PROBE_SA"] == "denied" and (code in DENIALS or not_trusted):
            state["denial"] = diagnostic(state, exc, protected)
            return "DENIED"
        raise
    state["status"] = getattr(grant, "status_code", None)
    state["request"] = getattr(grant.body, "request_id", None)
    c = getattr(grant.body, "credentials", None)
    protected.extend(getattr(c, name, None) for name in ("access_key_id", "access_key_secret", "security_token"))
    state["stage"] = "unexpected_grant"
    if env["PROBE_SA"] != "probe":
        raise ValueError()
    state["stage"] = "credentials"
    if not (c.access_key_id and c.access_key_secret and c.security_token):
        raise ValueError()
    state.clear()
    state["stage"] = "caller_client"
    client = Client(Config(**target, access_key_id=c.access_key_id,
                           access_key_secret=c.access_key_secret, security_token=c.security_token))
    state["stage"] = "GetCallerIdentity"
    response = client.get_caller_identity()
    state["status"] = getattr(response, "status_code", None)
    caller = response.body
    state["request"] = getattr(caller, "request_id", None)
    state["stage"] = "identity"
    expected = {f"acs:{service}::{account}:assumed-role/{role}/{session}"
                for service in ("sts", "ram")}
    if (caller.identity_type != "AssumedRoleUser" or caller.account_id != account
            or caller.arn.lower() not in expected):
        raise ValueError()
    return "VERIFIED"


if __name__ == "__main__":
    state = {"stage": "sdk_import"}
    protected = []
    logging.disable(logging.CRITICAL)
    with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        try:
            from alibabacloud_sts20150401.client import Client
            from alibabacloud_sts20150401.models import AssumeRoleWithOIDCRequest
            from alibabacloud_tea_openapi.utils_models import Config
            result = probe(state, protected)
        except Exception as error:
            try:
                result = "P1_FAILED " + diagnostic(state, error, protected)
            except Exception:
                result = "P1_FAILED stage=diagnostic code=Unknown http_status=unavailable RequestId=unavailable"
    print(result if result != "DENIED" else "DENIED " + state["denial"])
    sys.exit(0 if result in ("VERIFIED", "DENIED") else 1)
