"""Sign in to the campus iCourse site with Fudan UIS."""

import base64
import hmac
import html
import re
import time
from urllib.parse import unquote, urljoin

from Crypto.Cipher import PKCS1_v1_5
from Crypto.PublicKey import RSA

IDP = "https://id.fudan.edu.cn"
ICOURSE = "https://icourse.fudan.edu.cn"


def totp(secret, now=None):
    secret = "".join(secret.split()).upper().rstrip("=")
    if not secret:
        raise ValueError("Set OTP_SECRET for two-factor login")
    try:
        key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    except ValueError:
        raise ValueError("OTP_SECRET must be Base32") from None
    counter = int(time.time() if now is None else now) // 30
    digest = hmac.digest(key, counter.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 15
    value = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    return f"{value % 1000000:06d}"


def authenticate(session, config):
    account, password = config.get("ID"), config.get("PASSWORD")
    if not account or not password:
        raise ValueError("Set ID and PASSWORD in .env.local")
    # This session is used only for campus login, APIs and video downloads.
    # Ignore workstation proxies while retaining the configured CA trust bundle.
    session.trust_env = False
    session.verify = config.get("REQUESTS_CA_BUNDLE") or config.get("CURL_CA_BUNDLE") or session.verify
    session.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0"

    login = session.get(ICOURSE + "/casapi/index.php", timeout=(10, 60), params={
        "r": "auth/login", "school_login": 1, "tenant_code": 222, "forward": ICOURSE + "/",
    })
    login.raise_for_status()
    sources = [login.url, *(hop.headers.get("Location", "") for hop in reversed(login.history)),
               login.text[:5000]]
    match = re.search(r"""[?&]lck=([^&#"'\s<>]+)""", "\n".join(sources))
    if not match:
        raise RuntimeError("Campus login unavailable")
    context = {"lck": unquote(match[1]), "entityId": ICOURSE}
    headers = {"Origin": IDP, "Referer": IDP + "/ac/"}

    def request(method, path, **kwargs):
        response = session.request(method, IDP + "/idp/" + path, headers=headers, timeout=(10, 60), **kwargs)
        response.raise_for_status()
        return response

    methods = request("POST", "authn/queryAuthMethods", json=context).json()
    chain = next((m["authChainCode"] for m in methods.get("data", [])
                  if m.get("moduleCode") == "userAndPwd"), None)
    if not chain:
        raise RuntimeError("Password login unavailable")
    pub = request("GET", "authn/getJsPublicKey").json()["data"]
    cipher = PKCS1_v1_5.new(RSA.import_key(base64.b64decode(pub)))
    encrypted = base64.b64encode(cipher.encrypt(password.encode())).decode()
    context["requestType"] = methods.get("requestType", "chain_type")
    challenge = request("POST", "authn/authExecute", json={
        **context, "authChainCode": chain, "authModuleCode": "userAndPwd",
        "authPara": {"loginName": account, "password": encrypted, "verifyCode": ""},
    }).json()
    if str(challenge.get("code")) != "200":
        raise RuntimeError("Login failed. Check ID and PASSWORD.")
    if challenge.get("second"):
        if "userAndOtp" not in (challenge.get("moduleCodes") or []):
            raise RuntimeError("Unsupported second factor (TOTP required)")
        challenge = request("POST", "authn/authExecute", json={
            **context, "authChainCode": challenge["authChainCode"],
            "requestNumber": challenge["requestNumber"], "authModuleCode": "userAndOtp",
            "authPara": {"loginName": challenge.get("userName") or account,
                         "otpCode": totp(config.get("OTP_SECRET") or "")},
        }).json()
    token = challenge.get("loginToken")
    if str(challenge.get("code")) != "200" or challenge.get("second") or not token:
        raise RuntimeError("Login incomplete. Check OTP_SECRET and system time.")
    page = request("POST", "authCenter/authnEngine", data={"loginToken": token})
    ticket = (re.search(r'locationValue\s*=\s*"([^"]*ticket=[^"]*)"', page.text)
              or re.search(r"""(https?://[^\s"'<>]*ticket=[^\s"'<>]*)""", page.text))
    if not ticket:
        raise RuntimeError("Missing CAS ticket")
    session.get(urljoin(page.url, html.unescape(ticket[1])), timeout=(10, 60)).raise_for_status()

    response = session.get(ICOURSE + "/userapi/v1/infosimple", timeout=(10, 60))
    response.raise_for_status()
    result = response.json()
    user = result.get("params") or result.get("data") or {}
    if result.get("code") not in (0, 200) or not user.get("id"):
        raise RuntimeError("iCourse session verification failed")
    return user
