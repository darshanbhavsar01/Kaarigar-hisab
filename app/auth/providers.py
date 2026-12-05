"""Who delivers the login code.

Two kinds of provider:
- `owns_codes = False` (console): our code makes the 6 digits, stores an HMAC of them,
  and the provider only delivers the message.
- `owns_codes = True` (Twilio Verify): the provider makes, sends and checks the code
  itself; we never see it. This is what lets us send in India with no DLT registration
  and no WhatsApp Business number of our own.
"""

import logging
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.config import Settings, get_settings

log = logging.getLogger(__name__)

TWILIO_VERIFY = "https://verify.twilio.com/v2/Services/{sid}"
# Twilio Verify message languages. Unlisted languages get Twilio's English template (it
# is only a code and one short line); add "gu" once Twilio's supported-languages page
# lists Gujarati.
TWILIO_LOCALES = {"en": "en", "hi": "hi", "hinglish": "hi"}
TWILIO_TIMEOUT_S = 10.0


class OtpProviderError(Exception):
    """The code could not be sent or checked (network, bad config, provider refusal)."""


class OtpProvider(Protocol):
    name: str
    owns_codes: bool

    def send(self, phone: str, channel: str, lang: str, code: str | None) -> None: ...

    def check(self, phone: str, code: str) -> bool: ...


@dataclass
class ConsoleOtp:
    """Development and tests: the code goes to the server log, never to a phone."""

    name: str = "console"
    owns_codes: bool = False
    # Last code per phone, so tests (and the local-only hint on screen) can read it.
    last_code: dict[str, str] = field(default_factory=dict)

    def send(self, phone: str, channel: str, lang: str, code: str | None) -> None:
        assert code is not None
        self.last_code[phone] = code
        log.warning("login code for %s via %s: %s (console provider)", phone, channel, code)

    def check(self, phone: str, code: str) -> bool:
        raise NotImplementedError("console codes are checked against their stored hash")


@dataclass
class TwilioVerifyOtp:
    account_sid: str
    auth_token: str
    service_sid: str
    client: httpx.Client | None = None
    name: str = "twilio"
    owns_codes: bool = True

    def _post(self, path: str, data: dict[str, str]) -> httpx.Response:
        url = TWILIO_VERIFY.format(sid=self.service_sid) + path
        client = self.client or httpx.Client(timeout=TWILIO_TIMEOUT_S)
        try:
            return client.post(url, data=data, auth=(self.account_sid, self.auth_token))
        except httpx.HTTPError as exc:
            raise OtpProviderError(f"twilio unreachable: {exc}") from exc
        finally:
            if self.client is None:
                client.close()

    def send(self, phone: str, channel: str, lang: str, code: str | None) -> None:
        data = {"To": phone, "Channel": channel}
        if lang in TWILIO_LOCALES:
            data["Locale"] = TWILIO_LOCALES[lang]
        response = self._post("/Verifications", data)
        if response.status_code >= 300:
            log.warning("twilio send failed %s: %s", response.status_code, response.text[:300])
            raise OtpProviderError(f"twilio send {response.status_code}")

    def check(self, phone: str, code: str) -> bool:
        response = self._post("/VerificationCheck", {"To": phone, "Code": code})
        # 404: no pending verification (expired, already used, or too many wrong tries).
        if response.status_code == 404:
            return False
        if response.status_code >= 300:
            log.warning("twilio check failed %s: %s", response.status_code, response.text[:300])
            raise OtpProviderError(f"twilio check {response.status_code}")
        return response.json().get("status") == "approved"


_console = ConsoleOtp()


def build_provider(settings: Settings) -> OtpProvider:
    if settings.otp_provider == "twilio":
        if not (
            settings.twilio_account_sid
            and settings.twilio_auth_token
            and settings.twilio_verify_service_sid
        ):
            raise OtpProviderError("OTP_PROVIDER=twilio needs the three TWILIO_* settings")
        return TwilioVerifyOtp(
            settings.twilio_account_sid,
            settings.twilio_auth_token,
            settings.twilio_verify_service_sid,
        )
    return _console


def get_otp_provider() -> OtpProvider:
    """FastAPI dependency; tests override it."""
    return build_provider(get_settings())
