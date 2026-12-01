"""Verify native iOS Google identities; never trust an email supplied in headers."""
import threading

import cachecontrol
from google.auth import exceptions
from google.auth.transport.requests import Request
from google.oauth2 import id_token
import requests


class InvalidIdentity(ValueError):
    pass


class IdentityUnavailable(Exception):
    pass


class GoogleIdentity:
    def __init__(self, client_id):
        if not client_id or not client_id.endswith('.apps.googleusercontent.com'):
            raise ValueError('ARGOS_IOS_GOOGLE_CLIENT_ID must identify the native iOS client')
        self.client_id = client_id
        self.local = threading.local()

    def verify(self, token):
        if not token or len(token) > 8192:
            raise InvalidIdentity('Google sign-in required')
        if not hasattr(self.local, 'request'):
            self.local.request = Request(session=cachecontrol.CacheControl(requests.Session()))
        def fetch(*args, **kwargs):
            kwargs['timeout'] = 5
            return self.local.request(*args, **kwargs)
        try:
            claims = id_token.verify_oauth2_token(token, fetch, audience=self.client_id)
        except exceptions.TransportError as exc:
            raise IdentityUnavailable() from exc
        except (ValueError, exceptions.GoogleAuthError) as exc:
            raise InvalidIdentity('Invalid or expired Google sign-in') from exc
        email = claims.get('email', '').strip().lower()
        if not claims.get('sub') or claims.get('email_verified') is not True or not email:
            raise InvalidIdentity('Verified Google account required')
        # Existing registered accounts are Gmail. For external domains Google
        # must be authoritative (Workspace), not just a past email verifier.
        if not email.endswith('@gmail.com') and not claims.get('hd'):
            raise InvalidIdentity('Google-hosted account required')
        return email
