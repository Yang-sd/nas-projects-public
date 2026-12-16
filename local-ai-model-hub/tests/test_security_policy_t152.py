import unittest

from local_ai_model_hub.security_policy import SecurityPolicy, SecurityPolicyError, verify_totp


class SecurityPolicyT152Test(unittest.TestCase):
    def test_production_tls_origin_and_totp_gates(self):
        with self.assertRaisesRegex(SecurityPolicyError, "tls"):
            SecurityPolicy(environment="production").validate()
        policy = SecurityPolicy(environment="production", tls_cert_path="/etc/cert.pem", tls_key_path="/etc/key.pem", allowed_origins=("https://hub.example",), admin_totp_secret="JBSWY3DPEHPK3PXP").validate()
        self.assertTrue(policy.origin_allowed("https://hub.example"))
        self.assertFalse(policy.origin_allowed("https://evil.example"))
        self.assertFalse(policy.admin_authorized("https://hub.example", "000000", now=59))

    def test_totp_rfc_vector_and_origin_scheme(self):
        self.assertTrue(verify_totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", "287082", now=59))
        with self.assertRaisesRegex(SecurityPolicyError, "https"):
            SecurityPolicy(allowed_origins=("http://localhost",)).validate()


if __name__ == "__main__":
    unittest.main()
