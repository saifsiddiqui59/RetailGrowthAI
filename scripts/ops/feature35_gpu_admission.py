"""Protected shared F3/F5 single-execution admission candidate.

A real Azure Blob lease excludes cooperating launchers. The dedicated blob must
already exist; never create resources or break/expire a lease automatically.
The same protocol must be adopted by all F3/F5 start paths before activation.
"""
from email.utils import formatdate
from uuid import UUID
from urllib.request import Request, build_opener, HTTPRedirectHandler

ACCOUNT = "rgaid4e5ddbdf0d21d96"
GROUP = "rg-retailgrowth-dev"
CONTAINER = "retailgrowth-dev-gpu-admission"
BLOB = "feature35-exclusive-v1"
URL = f"https://{ACCOUNT}.blob.core.windows.net/{CONTAINER}/{BLOB}?comp=lease"

class AdmissionDenied(RuntimeError):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def verify_target(az, subscription):
    account = az(["storage","account","show","--name",ACCOUNT,"--resource-group",GROUP,"--subscription",subscription])
    expected = f"/subscriptions/{subscription}/resourceGroups/{GROUP}/providers/Microsoft.Storage/storageAccounts/{ACCOUNT}"
    if (not isinstance(account,dict) or str(account.get("id","")).lower()!=expected.lower()
            or account.get("allowBlobPublicAccess") is not False
            or account.get("enableHttpsTrafficOnly") is not True
            or account.get("primaryEndpoints",{}).get("blob")!=f"https://{ACCOUNT}.blob.core.windows.net/"):
        raise AdmissionDenied("Exact private DEV admission storage required")
    token = az(["account","get-access-token","--resource","https://storage.azure.com/","--subscription",subscription])
    token = token.get("accessToken") if isinstance(token,dict) else None
    if not isinstance(token,str) or not 16<=len(token)<=32768 or any(ch.isspace() for ch in token):
        raise AdmissionDenied("Protected Entra storage token required")
    return token

def acquire(az, subscription, *, lease_id, open_request=None):
    # Unique reviewed ID per launch, persisted by protected coordinator before
    # this call. Do NOT reuse after uncertain acquire/start.
    try:
        if str(UUID(lease_id))!=lease_id or UUID(lease_id).version!=4:
            raise ValueError()
    except (ValueError,TypeError,AttributeError) as exc:
        raise AdmissionDenied("Fresh protected UUIDv4 admission ID required") from exc
    token = verify_target(az,subscription)
    request=Request(URL, data=b"", method="PUT", headers={
        "Authorization":"Bearer "+token,
        "x-ms-version":"2023-11-03",
        "x-ms-date":formatdate(usegmt=True),
        "x-ms-lease-action":"acquire",
        "x-ms-lease-duration":"-1",
        "x-ms-proposed-lease-id":lease_id,
        "Content-Length":"0"})
    opener=open_request or build_opener(NoRedirect()).open
    try:
        with opener(request,timeout=20) as response:
            if response.status!=201 or response.geturl()!=URL or response.headers.get("x-ms-lease-id")!=lease_id:
                raise AdmissionDenied("Shared GPU lease acquisition not confirmed")
    except Exception:
        # No auto retry, release or break, even on a lost response.
        raise AdmissionDenied("Shared GPU lease unavailable or uncertain; no start permitted") from None
    return True
