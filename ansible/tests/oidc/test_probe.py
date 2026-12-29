"""Offline smoke test against the real SDK's request and response models."""
import os
from pathlib import Path
import sys
from unittest.mock import patch
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'files/oidc'))
import probe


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

    def test_no_raw_diagnostics(self):
        secret = "eyJ.TEST.signature STS.TEST-AK TEST-SK TEST-TOKEN"
        exc = Exception(secret)
        exc.code = secret
        exc.data = {"RequestId": secret, "Credentials": secret}
        self.assertEqual(probe.diagnostic({"stage": "credentials"}, exc),
                         "P1_FAILED stage=credentials code=OtherServiceError RequestId=unavailable")

    @patch.object(probe.Client, 'do_rpcrequest')
    def test_approved_diagnostic(self, rpc):
        exc = Exception("SECRET")
        exc.code = "InvalidOIDCToken"
        exc.data = {"RequestId": "ABCDEF12-1234-5678-9ABC-0123456789AB"}
        rpc.side_effect = exc
        state = {}
        with self.assertRaises(Exception):
            probe.probe(state)
        self.assertEqual(probe.diagnostic(state, exc),
                         "P1_FAILED stage=AssumeRoleWithOIDC code=InvalidOIDCToken "
                         "RequestId=ABCDEF12-1234-5678-9ABC-0123456789AB")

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
