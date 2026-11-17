import json,base64
from pathlib import Path
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from app.core.config import settings
import time
import re

# Specific procurement-related search terms.
TERMS = [
    "quotation",
    "quote",
    "RFQ",
    "purchase order",
    "invoice",
    "commercial offer",
    "price list",
    "rate contract",
    "vendor agreement",
    "delivery schedule",
    "revised quotation"
]

SUPPORTED_ATTACHMENT_TYPES = (
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv"
)

# Terms that indicate actual commercial information.
COMMERCIAL_TERMS = [
    "unit price",
    "total amount",
    "grand total",
    "quantity",
    "payment terms",
    "delivery date",
    "warranty",
    "tax",
    "GST",
    "shipping",
    "freight",
    "discount",
    "quotation",
    "purchase order",
    "invoice",
    "RFQ",
    "revised offer"
]


def build_query(after=None, before=None, label=None):
    q = "{" + " ".join(f'"{x}"' for x in TERMS) + "}"

    if after:
        q += f" after:{after.replace('-', '/')}"

    if before:
        q += f" before:{before.replace('-', '/')}"

    if label:
        q += f" label:{label}"

    return q


def calculate_relevance(message):
    """
    Calculate procurement relevance using deterministic rules.
    Maximum score: 100.
    """

    subject = message.get("subject", "").lower()
    body = message.get("body_text", "").lower()
    attachments = message.get("attachments", [])

    score = 0
    reasons = []

    # 1. Procurement-related subject
    if any(term.lower() in subject for term in TERMS):
        score += 35
        reasons.append("Procurement-related subject")

    # 2. Commercial information in email body
    matched_terms = [
        term for term in COMMERCIAL_TERMS
        if term.lower() in body
    ]

    if len(matched_terms) >= 3:
        score += 30
        reasons.append("Contains commercial information")
    elif len(matched_terms) >= 1:
        score += 15
        reasons.append("Contains procurement-related details")

    # 3. Relevant document attachments
    relevant_attachments = [
        attachment for attachment in attachments
        if Path(attachment["filename"]).suffix.lower()
        in SUPPORTED_ATTACHMENT_TYPES
    ]

    if relevant_attachments:
        score += 20
        reasons.append("Contains quotation/invoice document attachments")

    # 4. Commercial identifiers
    if re.search(
        r"\b(?:RFQ|PO|INV|QT)[-/ ]?[A-Z0-9-]{3,}\b",
        subject + " " + body,
        re.IGNORECASE
    ):
        score += 15
        reasons.append("Contains commercial document reference")

    return {
        "score": min(score, 100),
        "reasons": reasons,
        "relevant_attachments": len(relevant_attachments)
    }


def search_messages(raw, after=None, before=None, label=None, limit=25):

    svc = service(raw)
    q = build_query(after, before, label)

    result = svc.users().messages().list(
        userId="me",
        q=q,
        maxResults=min(limit, 50)
    ).execute()

    out = []
    scanned = 0

    for item in result.get("messages", []):

        msg = svc.users().messages().get(
            userId="me",
            id=item["id"],
            format="full"
        ).execute()

        headers = {
            h["name"].lower(): h["value"]
            for h in msg.get("payload", {}).get("headers", [])
        }

        message = {
            "gmail_message_id": item["id"],
            "thread_id": msg.get("threadId"),
            "from": headers.get("from", ""),
            "to": headers.get("to", ""),
            "subject": headers.get("subject", "(no subject)"),
            "date": headers.get("date", ""),
            "snippet": msg.get("snippet", ""),
            "body_text": _body_text(msg.get("payload", {})),
            "attachments": _attachments(msg.get("payload", {}))
        }

        scanned += 1

        relevance = calculate_relevance(message)

        message["relevance_score"] = relevance["score"]
        message["relevance_reasons"] = relevance["reasons"]

        # Only return potentially useful procurement emails.
        if relevance["score"] >= 50:
            out.append(message)

    return q, out

# Temporary PKCE verifier storage.
# Suitable for local development with a single backend process.
_pending_verifiers = {}


def flow(state=None, code_verifier=None):
    path = Path(settings.google_oauth_client_secret_file)

    if not path.exists():
        raise FileNotFoundError(
            f"OAuth client file not found: {path}"
        )

    f = Flow.from_client_secrets_file(
        str(path),
        scopes=settings.gmail_scopes.split(),
        redirect_uri=settings.google_oauth_redirect_uri,
        state=state,
        autogenerate_code_verifier=True
    )

    # Restore the original PKCE verifier during callback.
    if code_verifier:
        f.code_verifier = code_verifier

    return f


def save_verifier(state, verifier):
    _pending_verifiers[state] = {
        "verifier": verifier,
        "created_at": time.time()
    }


def get_verifier(state):
    item = _pending_verifiers.pop(state, None)

    if not item:
        return None

    # Expire pending OAuth attempts after 10 minutes.
    if time.time() - item["created_at"] > 600:
        return None

    return item["verifier"]




def service(raw): return build("gmail","v1",credentials=Credentials.from_authorized_user_info(json.loads(raw)),cache_discovery=False)
def _decode_part(data):
    try: return base64.urlsafe_b64decode(data + "===").decode("utf-8", errors="ignore")
    except Exception: return ""
def _body_text(payload):
    chunks=[]
    def walk(part):
        mime=part.get("mimeType", "")
        body=part.get("body", {}).get("data")
        if body and mime in ("text/plain", "text/html"):
            text=_decode_part(body)
            if mime == "text/plain": chunks.append(text)
        for child in part.get("parts", []): walk(child)
    walk(payload)
    return "\n".join(chunks)
def _attachments(payload):
    out=[]
    def walk(part):
        body=part.get("body",{}); name=part.get("filename")
        if name and body.get("attachmentId"):out.append({"filename":name,"attachment_id":body["attachmentId"],"mime_type":part.get("mimeType")})
        for p in part.get("parts",[]):walk(p)
    walk(payload);return out
def search_messages(raw,after=None,before=None,label=None,limit=50):
    svc=service(raw);q=build_query(after,before,label)
    result=svc.users().messages().list(userId="me",q=q,maxResults=min(limit,100)).execute();out=[]
    for item in result.get("messages",[]):
        msg=svc.users().messages().get(userId="me",id=item["id"],format="full").execute()
        headers={h["name"].lower():h["value"] for h in msg.get("payload",{}).get("headers",[])}
        out.append({"gmail_message_id":item["id"],"thread_id":msg.get("threadId"),"from":headers.get("from",""),"to":headers.get("to",""),"subject":headers.get("subject","(no subject)"),"date":headers.get("date",""),"snippet":msg.get("snippet",""),"body_text":_body_text(msg.get("payload",{})),"attachments":_attachments(msg.get("payload",{}))})
    return q,out
def download_attachment(raw, message_id, attachment_id):
    data=service(raw).users().messages().attachments().get(userId="me",messageId=message_id,id=attachment_id).execute()
    return base64.urlsafe_b64decode(data["data"] + "===")
def send(raw,to,subject,body,attachments):
    msg=MIMEMultipart();msg["to"]=to;msg["subject"]=subject;msg.attach(MIMEText(body,"plain","utf-8"))
    for filename in attachments:
        p=Path(filename)
        if not p.exists():raise FileNotFoundError(p.name)
        part=MIMEBase("application","octet-stream");part.set_payload(p.read_bytes());encoders.encode_base64(part);part.add_header("Content-Disposition",f'attachment; filename="{p.name}"');msg.attach(part)
    rawmsg=base64.urlsafe_b64encode(msg.as_bytes()).decode()
    return service(raw).users().messages().send(userId="me",body={"raw":rawmsg}).execute()
