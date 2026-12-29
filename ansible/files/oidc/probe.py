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
CODES = DENIALS | {
    "InvalidOIDCToken", "InvalidOIDCToken.Issuer", "InvalidOIDCToken.Audience",
    "InvalidOIDCToken.Signature", "InvalidOIDCToken.Expired", "InvalidIdentityToken",
    "InvalidParameter", "MissingParameter", "InvalidRoleArn", "InvalidParameter.RoleArn",
    "InvalidParameter.RoleSessionName", "InvalidParameter.OIDCProviderArn",
    "InvalidParameter.OIDCToken", "InvalidParameter.DurationSeconds", "InvalidParameter.DurationSecondsRange",
    "NoPermission.ResourceAccess", "Forbidden", "EntityNotExist.Role",
    "EntityNotExist.OIDCProvider", "SignatureDoesNotMatch", "InvalidAccessKeyId.NotFound",
    "InvalidSecurityToken.Expired", "InvalidSecurityToken.Malformed", "Throttling",
    "ServiceUnavailable", "InternalError", "InternalServerError", "SystemBusy",
}
REQUEST = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def diagnostic(state, exc):
    data = getattr(exc, "data", None)
    data = data if isinstance(data, dict) else {}
    code = getattr(exc, "code", None) or data.get("Code")
    if not isinstance(code, str) or code not in CODES:
        code = "OtherServiceError" if code else "Unknown"
        for kind in (TimeoutError, ConnectionError, FileNotFoundError, PermissionError,
                     ImportError, KeyError, AttributeError, TypeError, ValueError, OSError):
            if isinstance(exc, kind):
                code = kind.__name__
                break
    request = getattr(exc, "request_id", None) or data.get("RequestId") or state.get("request")
    if not isinstance(request, str) or not REQUEST.fullmatch(request):
        request = "unavailable"
    return f"P1_FAILED stage={state['stage']} code={code} RequestId={request}"


def probe(state=None):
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
        if env["PROBE_SA"] == "denied" and getattr(exc, "code", None) in DENIALS:
            return "DENIED"
        raise
    state["request"] = getattr(grant.body, "request_id", None)
    state["stage"] = "unexpected_grant"
    if env["PROBE_SA"] != "probe":
        raise ValueError()
    state["stage"] = "credentials"
    c = grant.body.credentials
    if not (c.access_key_id and c.access_key_secret and c.security_token):
        raise ValueError()
    state.clear()
    state["stage"] = "caller_client"
    client = Client(Config(**target, access_key_id=c.access_key_id,
                           access_key_secret=c.access_key_secret, security_token=c.security_token))
    state["stage"] = "GetCallerIdentity"
    caller = client.get_caller_identity().body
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
    logging.disable(logging.CRITICAL)
    with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        try:
            from alibabacloud_sts20150401.client import Client
            from alibabacloud_sts20150401.models import AssumeRoleWithOIDCRequest
            from alibabacloud_tea_openapi.utils_models import Config
            result = probe(state)
        except Exception as error:
            try:
                result = diagnostic(state, error)
            except Exception:
                result = "P1_FAILED stage=diagnostic code=Unknown RequestId=unavailable"
    print(result)
    sys.exit(0 if result in ("VERIFIED", "DENIED") else 1)
