import unittest
from datetime import datetime, timedelta, timezone
import json
import time
from types import SimpleNamespace
from unittest.mock import patch
from google.auth import exceptions
from argos_api.google_auth import GoogleIdentity, InvalidIdentity, IdentityUnavailable


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.identity = GoogleIdentity('native-ios.apps.googleusercontent.com')

    @patch('argos_api.google_auth.id_token.verify_oauth2_token')
    def test_native_audience_and_verified_google_email(self, verify):
        verify.return_value = dict(sub='google-subject', email='RIDER@gmail.com', email_verified=True)
        self.assertEqual(self.identity.verify('signed-token'), 'rider@gmail.com')
        self.assertEqual(verify.call_args.kwargs['audience'], 'native-ios.apps.googleusercontent.com')
        for claims in (dict(email='rider@gmail.com',email_verified=True),
                       dict(sub='subject',email='rider@gmail.com',email_verified=False),
                       dict(sub='subject',email='rider@example.test',email_verified=True)):
            verify.return_value=claims
            with self.assertRaises(InvalidIdentity): self.identity.verify('token')

    @patch('argos_api.google_auth.id_token.verify_oauth2_token')
    def test_invalid_signatures_expired_tokens_and_verifier_outages(self, verify):
        for error in (ValueError(),exceptions.GoogleAuthError()):
            verify.side_effect=error
            with self.assertRaises(InvalidIdentity): self.identity.verify('token')
        verify.side_effect=exceptions.TransportError()
        with self.assertRaises(IdentityUnavailable): self.identity.verify('token')
        for token in ('','x'*8193):
            with self.assertRaises(InvalidIdentity): self.identity.verify(token)

    def test_real_verifier_signature_audience_expiry_and_transport(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from google.auth import crypt, jwt
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'fixture')])
        now = datetime.now(timezone.utc)
        cert = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1)).sign(key, hashes.SHA256())
        pem = cert.public_bytes(serialization.Encoding.PEM).decode()
        calls = []
        def request(url, **kwargs):
            calls.append((url, kwargs))
            return SimpleNamespace(status=200, data=json.dumps({'fixture':pem}).encode())
        self.identity.local.request = request
        signer = crypt.RSASigner.from_string(key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()), key_id='fixture')
        claims = dict(iss='https://accounts.google.com', aud=self.identity.client_id,
                      iat=int(time.time())-10, exp=int(time.time())+3600,
                      sub='subject', email='rider@gmail.com', email_verified=True)
        token = jwt.encode(signer, claims).decode()
        self.assertEqual(self.identity.verify(token), 'rider@gmail.com')
        self.assertEqual(calls[0][1]['timeout'], 5)
        for invalid in ({**claims,'aud':'different-app'}, {**claims,'exp':int(time.time())-1},
                        {**claims,'iss':'https://attacker.invalid'}):
            with self.assertRaises(InvalidIdentity): self.identity.verify(jwt.encode(signer,invalid).decode())
        with self.assertRaises(InvalidIdentity): self.identity.verify(token[:-10]+'invalidsig')
