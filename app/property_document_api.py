"""Authenticated, citation-first property document Q&A. No generative guesses."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.chat_api import require_customer, get_agency_inventory
from app.property_documents import search_documents

router = APIRouter(prefix='/v1', tags=['Property Documents'])


class DocumentQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@router.post('/properties/{property_id}/documents/ask')
def ask_property_document(property_id: str, request: DocumentQuestion, identity=Depends(require_customer)):
    # Check inventory before returning evidence, even if document rows exist.
    valid_ids = {str(p['property_id']).upper() for p in get_agency_inventory(identity)}
    if property_id.upper() not in valid_ids:
        raise HTTPException(status_code=404, detail='Property not found.')
    references = search_documents(identity['agency_id'], property_id.upper(), request.question)
    if not references:
        return {'property_id': property_id.upper(), 'answer': 'I could not find that information in the available property documents.', 'sources': []}
    # Intentionally extractive: quote evidence instead of claiming an LLM-derived conclusion.
    return {'property_id': property_id.upper(),
            'answer': 'Relevant document passages are shown below. Please verify the details against the source.',
            'sources': references}
