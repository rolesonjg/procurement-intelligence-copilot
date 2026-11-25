import uuid
import shutil
from pathlib import Path
from datetime import datetime,timezone
from fastapi import APIRouter,Depends,HTTPException,UploadFile,File,Form,Request
from pydantic import BaseModel,EmailStr,Field
from fastapi.responses import RedirectResponse
from jose import jwt, JWTError
from datetime import timedelta
from sqlalchemy.orm import Session
from app.database.db import get_db
from app.database.models import User,Document,Analysis,GmailConnection,ApprovalEvent,EmailDraft
from app.core.security import current_user,hash_password,verify_password,create_access_token
from app.core.config import settings
from app.services.document_parser import extract_text,extract_basic_fields,extract_quote_fields,SUPPORTED
from app.services.quotation_engine import compare_quotations
from app.services.strategy import prepare_strategy
from app.agents.procurement_agent import run_procurement_agent
from app.integrations.market_search import search_market
from app.rag.ingestion import (
    ingest_text,
    retrieve,
    delete_user_collection
)
from app.integrations import gmail
import logging
router=APIRouter(prefix="/api")
class AuthIn(BaseModel): email:EmailStr;password:str=Field(min_length=8,max_length=72)
class AnalyzeIn(BaseModel): prompt:str="";current_document_ids:list[int]=[];historical_document_ids:list[int]=[];selected_vendor:str|None=None;confidential_constraints:dict={}
class GmailSearchIn(BaseModel): date_after:str|None=None;date_before:str|None=None;label:str|None=None;max_results:int=50
class DraftIn(BaseModel): analysis_id:int;recipient:EmailStr;subject:str;body:str;attachments:list[str]=[]
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=10000)
    current_document_ids: list[int] = Field(default_factory=list)
    conversation_id: str | None = None

def event(db,user,typ,obj,action,status,details=None):
    db.add(ApprovalEvent(owner_id=user.id,object_type=typ,object_id=str(obj),action=action,status=status,details=details or {}));db.commit()

@router.post("/auth/register")
def register(d:AuthIn,db:Session=Depends(get_db)):
    email=d.email.lower()
    if db.query(User).filter_by(email=email).first():raise HTTPException(409,"Email already registered")
    u=User(email=email,hashed_password=hash_password(d.password));db.add(u);db.commit();db.refresh(u)
    return {"access_token":create_access_token(u.id),"token_type":"bearer"}
@router.post("/auth/login")
def login(d:AuthIn,db:Session=Depends(get_db)):
    u=db.query(User).filter_by(email=d.email.lower()).first()
    if not u or not verify_password(d.password,u.hashed_password):raise HTTPException(401,"Invalid email or password")
    return {"access_token":create_access_token(u.id),"token_type":"bearer"}
@router.get("/me")
def me(user:User=Depends(current_user)):return {"id":user.id,"email":user.email,"role":user.role}

@router.post("/documents/upload")
async def upload(
    file: UploadFile = File(...),
    category: str = Form("document"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user)
):
    if category not in {"current_quote", "historical", "document"}:
        raise HTTPException(400, "Category must be current_quote, historical, or document")
    suffix = Path(file.filename or "").suffix.lower()

    if suffix not in SUPPORTED:
        raise HTTPException(
            400,
            f"Allowed types: {', '.join(sorted(SUPPORTED))}"
        )

    data = await file.read()

    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, "File too large")

    folder = Path(settings.upload_dir) / str(user.id)
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / f"{uuid.uuid4().hex}_{Path(file.filename).name}"
    path.write_bytes(data)

    try:
        extracted_text = extract_text(str(path))

        # Extract procurement-related fields
        extracted_data = extract_quote_fields(
            extracted_text,
            file.filename
        )

        if not extracted_data:
            extracted_data = extract_basic_fields(
                extracted_text,
                file.filename
            )

        # Save document in PostgreSQL
        doc = Document(
            owner_id=user.id,
            filename=Path(file.filename).name,
            category=category,
            status="PROCESSING",
            extracted_text=extracted_text,
            extracted_data=extracted_data
        )

        db.add(doc)
        db.flush()

        # Immediately ingest into the RAG knowledge base
        ingestion_result = ingest_text(
            content=extracted_text,
            document_id=f"user-{user.id}-doc-{doc.id}",
            owner_id=user.id,
            metadata={
                "filename": doc.filename,
                "source": "uploaded_document"
            }
        )

        doc.status = "INGESTED"

        db.commit()
        db.refresh(doc)

        return {
            "id": doc.id,
            "filename": doc.filename,
            "category": doc.category,
            "status": doc.status,
            "message": "Document uploaded and ingested successfully.",
            "extracted_data": doc.extracted_data,
            "ingestion": ingestion_result
        }

    except Exception as exc:
        db.rollback()

        if path.exists():
            path.unlink()

        logging.exception("Document ingestion failed")

        raise HTTPException(
            status_code=500,
            detail=f"Document ingestion failed: {type(exc).__name__}"
        )

@router.get("/documents")
def list_docs(category:str|None=None,db:Session=Depends(get_db),user:User=Depends(current_user)):
    q=db.query(Document).filter_by(owner_id=user.id)
    if category:q=q.filter_by(category=category)
    return [{"id":d.id,"filename":d.filename,"category":d.category,"status":d.status} for d in q.order_by(Document.id.desc()).all()]
    
@router.delete("/documents/reset")
def reset_user_documents(
    db: Session = Depends(get_db),
    user: User = Depends(current_user)
):
    # 1. Delete this user's ChromaDB collection
    delete_user_collection(user.id)

    # 2. Find this user's document IDs
    documents = db.query(Document).filter(
        Document.owner_id == user.id
    ).all()

    deleted_count = len(documents)

    # 3. Delete document-related approval events
    db.query(ApprovalEvent).filter(
        ApprovalEvent.owner_id == user.id,
        ApprovalEvent.object_type == "document"
    ).delete(synchronize_session=False)

    # 4. Delete this user's document records
    db.query(Document).filter(
        Document.owner_id == user.id
    ).delete(synchronize_session=False)

    db.commit()

    # 5. Delete uploaded documents and Gmail attachment files.
    # Preserve email_attachments because they may be used by drafts.
    user_folder = Path(settings.upload_dir) / str(user.id)

    if user_folder.exists():
        for item in user_folder.iterdir():

            if item.name == "email_attachments":
                continue

            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()

    return {
        "message": "Your ingestion data has been reset.",
        "deleted_documents": deleted_count
    }

@router.post("/documents/{doc_id}/approve")
def approve_doc(doc_id:int,db:Session=Depends(get_db),user:User=Depends(current_user)):
    d=db.get(Document,doc_id)
    if not d or d.owner_id!=user.id:raise HTTPException(404,"Document not found")
    if d.status!="PENDING_APPROVAL":raise HTTPException(409,"Document is not pending approval")
    # Gmail candidates are only ingested after explicit approval. On approval, fetch full
    # message text and its attachments, parse supported attachments, then index the material.
    ingest_payload=d.extracted_text
    if d.category == "gmail":
        connection=db.query(GmailConnection).filter_by(owner_id=user.id).first()
        if not connection: raise HTTPException(409,"Gmail connection is missing")
        email_meta=d.extracted_data or {}
        ingest_payload += "\n\n" + email_meta.get("body_text", "")
        for attachment in email_meta.get("attachments", []):
            filename=Path(attachment.get("filename", "attachment.bin")).name
            suffix=Path(filename).suffix.lower()
            if suffix not in SUPPORTED: continue
            raw_bytes=gmail.download_attachment(connection.credentials_json,email_meta["gmail_message_id"],attachment["attachment_id"])
            folder=Path(settings.upload_dir)/str(user.id);folder.mkdir(parents=True,exist_ok=True)
            local_path=folder/f"gmail_{uuid.uuid4().hex}_{filename}";local_path.write_bytes(raw_bytes)
            try: ingest_payload += "\n\n[ATTACHMENT: " + filename + "]\n" + extract_text(str(local_path))
            except Exception: pass
    result = ingest_text(
        content=ingest_payload,
        document_id=f"user-{user.id}-doc-{d.id}",
        owner_id=user.id,
        metadata={
            "filename": d.filename,
            "source": d.category
        }
    )
    d.extracted_text=ingest_payload
    d.status="INGESTED";d.approved_by=user.id;d.approved_at=datetime.now(timezone.utc)
    event(db,user,"document",d.id,"RAG_INGESTION","APPROVED",{"filename":d.filename})
    return {"status":d.status,"ingestion":result}
@router.post("/documents/{doc_id}/reject")
def reject_doc(doc_id:int,db:Session=Depends(get_db),user:User=Depends(current_user)):
    d=db.get(Document,doc_id)
    if not d or d.owner_id!=user.id:raise HTTPException(404,"Document not found")
    if d.status!="PENDING_APPROVAL":raise HTTPException(409,"Document is not pending approval")
    d.status="REJECTED";event(db,user,"document",d.id,"RAG_INGESTION","REJECTED",{"filename":d.filename});return {"status":d.status}
@router.post("/quotations/compare")
def compare(quotes:list[dict],user:User=Depends(current_user)):return compare_quotations(quotes)


@router.post("/strategy/prepare")
def prepare(
    d: AnalyzeIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user)
):
    # 1. Retrieve current vendor quotations
    curr = (
        db.query(Document)
        .filter(
            Document.owner_id == user.id,
            Document.id.in_(d.current_document_ids),
            Document.category == "current_quote",
            Document.status.in_(["UPLOADED", "INGESTED"])
        )
        .all()
        if d.current_document_ids else []
    )

    # 2. Retrieve selected historical documents
    # Includes approved Gmail documents
    hist = (
        db.query(Document)
        .filter(
            Document.owner_id == user.id,
            Document.id.in_(d.historical_document_ids),
            Document.category.in_(["historical", "gmail"]),
            Document.status == "INGESTED"
        )
        .all()
        if d.historical_document_ids else []
    )

    # 3. Check whether the user provided any useful input
    if not curr and not hist and not d.prompt.strip():
        raise HTTPException(
            status_code=422,
            detail="Please provide a procurement requirement, "
                   "a current quotation, or a historical reference document."
        )

    # 4. Prepare historical context
    historical = "\n\n".join(
        doc.extracted_text[:5000]
        for doc in hist
        if doc.extracted_text
    )

    # 5. Retrieve additional historical evidence through RAG
    if not historical and d.prompt.strip():
        historical = retrieve(
    	d.prompt,
    	user_id=user.id
	) or ""

    # 6. Prepare quotation data
    quotes = []

    for doc in curr:
        x = doc.extracted_data or {}

        quotes.append({
            "vendor_name": (
                x.get("vendor_name")
                or Path(doc.filename).stem
            ),
            "product_name": d.prompt[:100],
            "product_specifications": x.get("product_specifications"),
            "quantity": x.get("quantity"),
            "unit_of_measure": x.get("unit_of_measure"),
            "unit_price": x.get("unit_price"),
            "currency": x.get("currency", "INR"),
            "taxes": x.get("taxes"),
            "shipping": x.get("shipping"),
            "warranty": x.get("warranty"),
            "installation": x.get("installation"),
            "payment_terms": x.get("payment_terms"),
            "delivery_schedule": x.get("delivery_schedule"),
            "source_document": doc.filename
        })

    # 7. Compare quotations only when current quotations exist
    comparison = compare_quotations(quotes) if quotes else None

    # 8. Market research when historical evidence is insufficient
    market, sources = ("", [])

    if not historical or len(historical) < 80:
        market, sources = search_market(
            d.prompt or "procurement market pricing benchmarks"
        )

    # 9. Determine analysis mode
    if curr and hist:
        analysis_mode = "full_analysis"

    elif curr:
        analysis_mode = "quotation_analysis"

    elif hist:
        analysis_mode = "historical_analysis"

    else:
        analysis_mode = "preliminary_strategy"

    # 10. Generate negotiation strategy
    strategy = prepare_strategy(
        d.prompt,
        comparison,
        historical,
        market,
        d.selected_vendor or ""
    )

    # 11. Save analysis
    analysis = Analysis(
        owner_id=user.id,
        user_prompt=d.prompt,
        current_document_ids=[doc.id for doc in curr],
        historical_document_ids=[doc.id for doc in hist],
        comparison=comparison,
        strategy=strategy,
        selected_vendor=d.selected_vendor,
        confidential_constraints=d.confidential_constraints
    )

    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    # 12. Return result
    return {
        "analysis_id": analysis.id,
        "analysis_mode": analysis_mode,
        "comparison": comparison,
        "strategy": strategy,
        "market_sources": sources,
        "market_research_used": bool(market),
        "historical_context_used": bool(historical),
        "current_quotations_used": bool(quotes)
    }



@router.get("/analysis/{analysis_id}")
def get_analysis(analysis_id:int,db:Session=Depends(get_db),user:User=Depends(current_user)):
    a=db.get(Analysis,analysis_id)
    if not a or a.owner_id!=user.id:raise HTTPException(404,"Analysis not found")
    return {"id":a.id,"comparison":a.comparison,"strategy":a.strategy,"selected_vendor":a.selected_vendor}

# Gmail OAuth scaffold. Production deployment must add signed state/session binding and token encryption.
@router.get("/gmail/status")
def gmail_status(db:Session=Depends(get_db),user:User=Depends(current_user)):
    c=db.query(GmailConnection).filter_by(owner_id=user.id).first();return {"connected":bool(c),"email":c.email_address if c else None}

@router.get("/gmail/connect")
def gmail_connect(user: User = Depends(current_user)):
    try:
        f = gmail.flow()

        signed_state = jwt.encode(
            {
                "sub": str(user.id),
                "exp": datetime.now(timezone.utc)
                + timedelta(minutes=10)
            },
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm
        )

        url, state = f.authorization_url(
            state=signed_state,
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent"
        )

        # Save original PKCE verifier.
        gmail.save_verifier(state, f.code_verifier)

        return {
            "authorization_url": url,
            "state": state
        }

    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc))



@router.get("/gmail/oauth/callback")
def gmail_callback(
    code: str,
    state: str,
    db: Session = Depends(get_db)
):
    try:
        # Validate application OAuth state.
        claims = jwt.decode(
            state,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm]
        )

        owner_id = int(claims["sub"])

        user = db.get(User, owner_id)

        if not user:
            raise HTTPException(
                401,
                "OAuth user session is invalid"
            )

        # Retrieve the original PKCE verifier.
        verifier = gmail.get_verifier(state)

        if not verifier:
            raise HTTPException(
                400,
                "OAuth PKCE verifier missing or expired. Please reconnect Gmail."
            )

        # Reconstruct OAuth flow with original verifier.
        f = gmail.flow(
            state=state,
            code_verifier=verifier
        )

        # Exchange authorization code.
        f.fetch_token(code=code)

        raw = f.credentials.to_json()

        # Verify Gmail connection.
        profile = (
            gmail.service(raw)
            .users()
            .getProfile(userId="me")
            .execute()
        )

        connection = (
            db.query(GmailConnection)
            .filter_by(owner_id=user.id)
            .first()
        )

        if not connection:
            connection = GmailConnection(
                owner_id=user.id,
                credentials_json=raw
            )
            db.add(connection)

        connection.credentials_json = raw
        connection.email_address = profile.get("emailAddress")

        db.commit()

        return RedirectResponse(
            url=settings.frontend_url + "?gmail=connected",
            status_code=303
        )

    except HTTPException:
        raise

    except JWTError:
        raise HTTPException(
            401,
            "Invalid or expired OAuth state. Plea   se reconnect Gmail."
        )

    except Exception as exc:
        logging.exception("Gmail OAuth callback failed")

        raise HTTPException(
            400,
            f"Gmail OAuth failed: {type(exc).__name__}: {str(exc)}"
        )


@router.post("/gmail/search")
def gmail_search(
    d: GmailSearchIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user)
):
    connection = db.query(GmailConnection).filter_by(
        owner_id=user.id
    ).first()

    if not connection:
        raise HTTPException(409, "Connect Gmail first")

    try:
        query, messages = gmail.search_messages(
            connection.credentials_json,
            d.date_after,
            d.date_before,
            d.label,
            d.max_results
        )

    except Exception as exc:
        logging.exception("Gmail search failed")
        raise HTTPException(
            502,
            f"Gmail search failed: {type(exc).__name__}"
        )

    pending = []

    for message in messages:

        existing = db.query(Document).filter_by(
            owner_id=user.id,
            source_email_id=message["gmail_message_id"]
        ).first()

        if existing:
            continue

        doc = Document(
            owner_id=user.id,
            filename=message["subject"][:240],
            category="gmail",
            status="PENDING_APPROVAL",
            extracted_text=message["snippet"],
            extracted_data=message,
            source_email_id=message["gmail_message_id"]
        )

        db.add(doc)
        db.commit()
        db.refresh(doc)

        pending.append({
            "document_id": doc.id,
            **message
        })

    return {
        "gmail_query": query,
        "emails_scanned": min(d.max_results, 50),
        "relevant_emails_found": len(messages),
        "pending_approval": pending
    }



@router.get("/gmail/pending")
def gmail_pending(db:Session=Depends(get_db),user:User=Depends(current_user)):
    return [{"id":d.id,"email":d.extracted_data,"filename":d.filename} for d in db.query(Document).filter_by(owner_id=user.id,category="gmail",status="PENDING_APPROVAL").all()]

@router.post("/email/attachments")
async def upload_email_attachment(file:UploadFile=File(...),user:User=Depends(current_user)):
    suffix=Path(file.filename or "").suffix.lower()
    if suffix not in SUPPORTED: raise HTTPException(400,"Unsupported attachment type")
    data=await file.read()
    if len(data)>settings.max_upload_mb*1024*1024: raise HTTPException(413,"Attachment too large")
    folder=Path(settings.upload_dir)/str(user.id)/"email_attachments";folder.mkdir(parents=True,exist_ok=True)
    path=folder/f"{uuid.uuid4().hex}_{Path(file.filename).name}";path.write_bytes(data)
    return {"path":str(path),"filename":Path(file.filename).name}

@router.post("/email/drafts")
def create_draft(d:DraftIn,db:Session=Depends(get_db),user:User=Depends(current_user)):
    a=db.get(Analysis,d.analysis_id)
    if not a or a.owner_id!=user.id:raise HTTPException(404,"Analysis not found")
    private=[str(v).lower() for v in (a.confidential_constraints or {}).values() if v not in (None,"")]
    if any(v in d.body.lower() for v in private):raise HTTPException(422,"Email contains a confidential buyer constraint.")
    draft=EmailDraft(owner_id=user.id,analysis_id=a.id,recipient=d.recipient,subject=d.subject,body=d.body,attachments=d.attachments)
    db.add(draft);db.commit();db.refresh(draft)
    return {"draft_id":draft.id,"status":draft.status,"recipient":draft.recipient,"subject":draft.subject,"body":draft.body,"attachments":draft.attachments}
@router.post("/email/drafts/{draft_id}/approve")
def approve_draft(draft_id:int,db:Session=Depends(get_db),user:User=Depends(current_user)):
    d=db.get(EmailDraft,draft_id)
    if not d or d.owner_id!=user.id:raise HTTPException(404,"Draft not found")
    if d.status!="DRAFT_CREATED":raise HTTPException(409,"Draft is not awaiting approval")
    d.status="APPROVED_TO_SEND";d.approved_at=datetime.now(timezone.utc);event(db,user,"email_draft",d.id,"SEND_EMAIL","APPROVED",{"recipient":d.recipient})
    return {"draft_id":d.id,"status":d.status,"message":"Approved; separate send action is required."}
@router.post("/email/drafts/{draft_id}/send")
def send_draft(draft_id:int,db:Session=Depends(get_db),user:User=Depends(current_user)):
    d=db.get(EmailDraft,draft_id)
    if not d or d.owner_id!=user.id:raise HTTPException(404,"Draft not found")
    if d.status!="APPROVED_TO_SEND":raise HTTPException(403,"Backend approval is required before sending.")
    c=db.query(GmailConnection).filter_by(owner_id=user.id).first()
    if not c:raise HTTPException(409,"Connect Gmail first")
    try:result=gmail.send(c.credentials_json,d.recipient,d.subject,d.body,d.attachments)
    except Exception as exc:raise HTTPException(502,f"Gmail send failed: {type(exc).__name__}")
    d.status="EMAIL_SENT";d.sent_at=datetime.now(timezone.utc);d.gmail_message_id=result.get("id");db.commit()
    return {"draft_id":d.id,"status":d.status,"gmail_message_id":d.gmail_message_id}
@router.post("/chat")
def chat(
    d: ChatIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_user)
):

    # Get current quotations belonging to this user
    current_docs = []

    if d.current_document_ids:

        current_docs = (
            db.query(Document)
            .filter(
                Document.owner_id == user.id,
                Document.id.in_(d.current_document_ids),
                Document.category.in_(["current_quote", "document"]),
                Document.status.in_(["UPLOADED", "INGESTED"])
            )
            .all()
        )

    # Convert quotations into dictionaries
    quotes = []

    for doc in current_docs:

        data = doc.extracted_data or {}

        quotes.append({
            "vendor_name": data.get("vendor_name") or Path(doc.filename).stem,
            "product_name": data.get("product_name"),
            "product_specifications": data.get("product_specifications"),
            "quantity": data.get("quantity"),
            "unit_of_measure": data.get("unit_of_measure"),
            "unit_price": data.get("unit_price"),
            "currency": data.get("currency", "INR"),
            "taxes": data.get("taxes"),
            "shipping": data.get("shipping"),
            "warranty": data.get("warranty"),
            "installation": data.get("installation"),
            "payment_terms": data.get("payment_terms"),
            "delivery_schedule": data.get("delivery_schedule"),
            "source_document": doc.filename
        })

    # Client IDs are UUIDs only; the server namespaces them by authenticated user.
    try:
        conversation_uuid = str(uuid.UUID(d.conversation_id)) if d.conversation_id else str(uuid.uuid4())
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=422, detail="conversation_id must be a valid UUID")

    thread_id = f"user:{user.id}:conversation:{conversation_uuid}"
    checkpointer = getattr(request.app.state, "checkpointer", None)
    if checkpointer is None:
        raise HTTPException(status_code=503, detail="Persistent conversation memory is unavailable")

    try:

        result = run_procurement_agent(
            user_id=user.id,
            message=d.message,
            current_quotes=quotes,
            checkpointer=checkpointer,
            thread_id=thread_id,
        )

        return {
            "answer": result["answer"],
            "conversation_id": conversation_uuid,
            "tools_used": result["tools_used"],
            "agents_used": result.get("agents_used", []),
            "routing_reason": result.get("routing_reason", ""),
            "current_quotations_available": bool(quotes)
        }

    except Exception as exc:

        logging.exception("Procurement agent failed; request_id=%s", getattr(request.state, "request_id", "-"))

        raise HTTPException(
            status_code=502,
            detail="The procurement assistant could not complete this request. Please try again."
        )