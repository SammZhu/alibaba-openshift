"""Single in-pod STS assertion. Never expose tokens, exceptions or SDK responses."""
import os
import sys
from pathlib import Path

from alibabacloud_sts20150401.client import Client
from alibabacloud_sts20150401.models import AssumeRoleWithOIDCRequest
from alibabacloud_tea_openapi.utils_models import Config


def probe():
    env = os.environ
    arn = env["ALIBABA_CLOUD_ROLE_ARN"]
    account = arn.split(":")[3]
    role = arn.split("/")[1]
    session = "p1-" + env["PROBE_SA"]
    target = dict(endpoint=env["PROBE_STS_ENDPOINT"], region_id=env["PROBE_STS_REGION"], protocol="HTTPS")
    request = AssumeRoleWithOIDCRequest(
        oidctoken=Path(env["ALIBABA_CLOUD_OIDC_TOKEN_FILE"]).read_text().strip(),
        oidcprovider_arn=env["ALIBABA_CLOUD_OIDC_PROVIDER_ARN"],
        role_arn=arn, role_session_name=session, duration_seconds=900,
    )
    try:
        grant = Client(Config(**target)).assume_role_with_oidc(request)
    except Exception as exc:
        if env["PROBE_SA"] == "denied" and getattr(exc, "code", None) in (
                "AccessDenied", "NoPermission", "Forbidden.RAM"):
            return "DENIED"
        raise
    if env["PROBE_SA"] != "probe":
        raise ValueError()
    c = grant.body.credentials
    if not (c.access_key_id and c.access_key_secret and c.security_token):
        raise ValueError()
    caller = Client(Config(**target, access_key_id=c.access_key_id,
                           access_key_secret=c.access_key_secret,
                           security_token=c.security_token)).get_caller_identity().body
    expected = {f"acs:{service}::{account}:assumed-role/{role}/{session}"
                for service in ("sts", "ram")}
    if (caller.identity_type != "AssumedRoleUser" or caller.account_id != account
            or caller.arn.lower() not in expected):
        raise ValueError()
    return "VERIFIED"


if __name__ == "__main__":
    try:
        print(probe())
    except Exception:
        sys.exit("P1_FAILED")
