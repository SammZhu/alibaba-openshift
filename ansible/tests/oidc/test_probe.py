"""Offline smoke test against the real SDK's request and response models."""
import contextlib
import io
import json
import logging
import os
import runpy
from types import SimpleNamespace
from alibabacloud_tea_openapi.exceptions import ClientException
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'files/oidc'))
import probe

RID = "ABCDEF12-1234-5678-9ABC-0123456789AB"


class ProbeTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {
            'ALIBABA_CLOUD_ROLE_ARN': 'acs:ram::123:role/lab',
            'ALIBABA_CLOUD_OIDC_PROVIDER_ARN': 'acs:ram::123:oidc-provider/lab',
            'ALIBABA_CLOUD_OIDC_TOKEN_FILE': __file__,
            'PROBE_STS_REGION': 'cn-wulanchabu',
            'PROBE_STS_ENDPOINT': 'sts.cn-wulanchabu.aliyuncs.com',
            'PROBE_SA': 'probe',
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)

    @patch.object(probe.Client, 'do_rpcrequest')
    @patch.object(probe.Client, "call_api")
    def test_exchange(self, api, rpc):
        rpc.side_effect = [
            {'body': {'Credentials': {'AccessKeyId': 'fake', 'AccessKeySecret': 'fake', 'SecurityToken': 'fake'}}},
        ]
        api.return_value = {'body': {'AccountId': '123', 'IdentityType': 'AssumedRoleUser',
                      'Arn': 'acs:sts::123:assumed-role/lab/p1-probe'}}
        with patch.object(probe, 'Client', wraps=probe.Client) as clients:
            self.assertEqual(probe.probe(), 'VERIFIED')
        self.assertEqual(clients.call_count, 2)
        for call in clients.call_args_list:
            config = call.args[0]
            self.assertEqual(config.endpoint, 'sts.cn-wulanchabu.aliyuncs.com')
            self.assertEqual(config.region_id, 'cn-wulanchabu')
            self.assertEqual(config.protocol, 'HTTPS')
        self.assertEqual(rpc.call_args_list[0].args[0], 'AssumeRoleWithOIDC')
        self.assertEqual(rpc.call_args_list[0].args[4], 'Anonymous')
        self.assertEqual(api.call_args.args[0].action, 'GetCallerIdentity')

    @patch.object(probe.Client, 'do_rpcrequest')
    @patch.object(probe.Client, 'call_api')
    def test_wrong_session_is_not_verified(self, api, rpc):
        rpc.return_value = {'body': {'Credentials': {
            'AccessKeyId': 'fake', 'AccessKeySecret': 'fake', 'SecurityToken': 'fake'}}}
        api.return_value = {'body': {'AccountId': '123', 'IdentityType': 'AssumedRoleUser',
                                     'Arn': 'acs:sts::123:assumed-role/lab/other'}}
        with self.assertRaises(ValueError):
            probe.probe()

    def test_reject_sensitive_and_malformed_fields(self):
        for secret in ("eyJhbGciOiJub25lIn0.payload.signature", "STS.FakeTempKey",
                       "CAISsecuritytoken", "LTAIexample", "foo\nbar", "x" * 97,
                       "Error.eyJhbGciOiJub25lIn0.payload.signature", "x/{{injection}}"):
            exc = Exception(secret)
            exc.code = secret
            exc.data = {"RequestId": secret, "Credentials": secret, "statusCode": secret}
            self.assertEqual(probe.diagnostic({"stage": "credentials"}, exc),
                             "stage=credentials code=Redacted http_status=unavailable RequestId=unavailable")

    def test_sensitive_echo_in_structured_fields(self):
        exc = ClientException(code="OpaqueSecret", request_id=RID, status_code=400,
                              data={"Credentials": {"AccessKeySecret": "OpaqueSecret", "SecurityToken": RID}})
        self.assertEqual(probe.diagnostic({"stage": "AssumeRoleWithOIDC"}, exc),
                         "stage=AssumeRoleWithOIDC code=Redacted http_status=400 RequestId=unavailable")

    def test_structured_fallback_and_local_error(self):
        exc = Exception("do not parse: code: 403 request id: " + RID)
        state = {"stage": "token"}
        self.assertEqual(probe.diagnostic(state, exc),
                         "stage=token code=Unknown http_status=unavailable RequestId=unavailable")
        exc.data = {"code": "Vendor.Test_42-v2", "requestId": RID, "statusCode": "429"}
        self.assertEqual(probe.diagnostic(state, exc),
                         f"stage=token code=Vendor.Test_42-v2 http_status=429 RequestId={RID}")
        for invalid in (99, 600, True, "500\n", " 403", {"body": "SECRET"}):
            exc.status_code = invalid
            self.assertIn("http_status=unavailable", probe.diagnostic(state, exc))

    def run_main(self):
        out, err = io.StringIO(), io.StringIO()
        self.addCleanup(logging.disable, logging.root.manager.disable)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(probe.__file__, run_name="__main__")
        self.assertEqual(err.getvalue(), "")
        return result.exception.code, out.getvalue()

    @patch("darabonba.core.DaraCore.do_action")
    def test_anonymous_wire_request_and_unexpected_grant(self, transport):
        # Deliberately return a grant to the negative subject. No caller request
        # is permitted, and no response fields other than status and ID may escape.
        os.environ["PROBE_SA"] = "denied"
        body = {
            "RequestId": RID,
            "Credentials": {"AccessKeyId": "TEST_ID", "AccessKeySecret": "TEST_SECRET",
                            "SecurityToken": "TEST_SESSION"},
            "OIDCTokenInfo": {"Subject": "TEST_SUBJECT"},
            "AssumedRoleUser": {"Arn": "TEST_ARN"},
            "SourceIdentity": "TEST_SOURCE",
        }
        transport.return_value = SimpleNamespace(
            status_code=200, headers={}, body=io.BytesIO(json.dumps(body).encode()))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "projected"
            path.write_text("OFFLINE_TOKEN_MARKER")
            os.environ["ALIBABA_CLOUD_OIDC_TOKEN_FILE"] = str(path)
            self.assertEqual(self.run_main(), (1, "P1_FAILED stage=unexpected_grant "
                                               f"code=ValueError http_status=200 RequestId={RID}\n"))
        self.assertEqual(transport.call_count, 1)
        request = transport.call_args.args[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.protocol.upper(), "HTTPS")
        for key, value in {
            "Action": "AssumeRoleWithOIDC", "Version": "2015-04-01",
            "RoleArn": os.environ["ALIBABA_CLOUD_ROLE_ARN"],
            "OIDCProviderArn": os.environ["ALIBABA_CLOUD_OIDC_PROVIDER_ARN"],
            "OIDCToken": "OFFLINE_TOKEN_MARKER", "DurationSeconds": "900",
            "RoleSessionName": "p1-denied",
        }.items():
            self.assertTrue(str(request.query.get(key)) == value, key)
        names = {key.lower() for key in (*request.query, *request.headers)}
        self.assertFalse(names & {"signature", "signaturemethod", "signatureversion", "accesskeyid",
                                  "securitytoken", "authorization", "policy"})
        self.assertFalse(request.body)

    @patch("darabonba.core.DaraCore.do_action")
    def test_sdk_http_errors_and_expected_denial(self, transport):
        # Exercise the pinned SDK's actual decoding and exception constructors.
        for status, code, subject, expected in (
                (401, "Vendor.NewFailure_2-x", "probe", "P1_FAILED"),
                (503, "ServiceUnavailable.New", "probe", "P1_FAILED"),
                (403, "NoPermission.NotTrusted", "denied", "DENIED"),
                (401, "NoPermission.NotTrusted", "denied", "P1_FAILED"),
                (401, "AuthenticationFail.NoPermission", "denied", "P1_FAILED"),
                (403, "NoPermission.NotTrusted", "probe", "P1_FAILED"),
                (403, "Unexpected.Deny", "denied", "P1_FAILED"),
                (403, "AccessDenied", "denied", "DENIED")):
            os.environ["PROBE_SA"] = subject
            body = {"Code": code, "RequestId": RID, "Message": "NEVER_DISPLAY_MARKER",
                    "Credentials": {"AccessKeySecret": "NEVER_DISPLAY_MARKER"}}
            transport.return_value = SimpleNamespace(
                status_code=status, headers={}, body=io.BytesIO(json.dumps(body).encode()))
            self.assertEqual(self.run_main(), (int(expected != "DENIED"),
                f"{expected} stage=AssumeRoleWithOIDC code={code} http_status={status} RequestId={RID}\n"))

    @patch.object(probe.Client, "do_rpcrequest")
    @patch.object(probe.Client, "call_api")
    def test_caller_error_never_reuses_grant_id_or_prints_credentials(self, api, rpc):
        values = {"AccessKeyId": "ExampleTemporaryAK", "AccessKeySecret": "ExampleTemporarySK",
                  "SecurityToken": "ExampleTemporaryToken"}
        rpc.return_value = {"body": {"Credentials": values, "RequestId": RID}, "statusCode": 200}
        for secret in values.values():
            def fail(*args, **kwargs):
                print(secret, file=sys.stderr)
                print(secret)
                raise ClientException(code="Error." + secret, status_code=403, message=secret)
            api.side_effect = fail
            self.assertEqual(self.run_main(), (1, "P1_FAILED stage=GetCallerIdentity "
                                                "code=Redacted http_status=403 RequestId=unavailable\n"))

    @patch.object(probe.Client, 'do_rpcrequest')
    def test_negative_requires_denial(self, rpc):
        os.environ['PROBE_SA'] = 'denied'
        rpc.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            probe.probe()
        rpc.side_effect = Exception()
        rpc.side_effect.code = 'AccessDenied'
        self.assertEqual(probe.probe(), 'DENIED')
        rpc.side_effect = None
        rpc.return_value = {'body': {}}
        with self.assertRaises(ValueError):
            probe.probe()


if __name__ == '__main__':
    unittest.main()
