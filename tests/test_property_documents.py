"""Step 26 document retrieval tests: isolated SQLite, no OpenAI calls."""
import pytest
from fastapi.testclient import TestClient
from app import database, chat_api
from app.api import app
from app import customer_sessions
from app.property_documents import import_document, search_documents, read_pages

@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(database, 'DATABASE_PATH', tmp_path/'rag_test.db')

    # Anvaro test setup: published examples
    if __package__:
        from .anvaro_example_inventory import published_examples
    else:
        from anvaro_example_inventory import published_examples
    published_examples(tmp_path, 'AGENCY001',
        [{'property_id': 'AG001'}]
    )
    customer_sessions.initialize_customer_sessions()
    customer = customer_sessions.create_demo_customer('AGENCY001')
    monkeypatch.setattr(chat_api, 'authenticate_agency', lambda key: 'AGENCY001' if key=='test-agency' else None)
    monkeypatch.setattr(chat_api, 'list_authenticated_properties', lambda key: {'status':'success','agency_id':'AGENCY001', 'properties':[{'property_id':'AG001'}]})
    path = tmp_path/'brochure.txt'
    path.write_text('Property AG001. The apartment includes a private balcony. The EPC rating is B. Parking is not included. Pets require landlord approval.', encoding='utf-8')
    import_document('AGENCY001','AG001',path)
    with TestClient(app) as client:
        yield client, {'Authorization':'Bearer test-agency','X-Customer-Token':customer['customer_token']}, tmp_path

def test_retrieves_relevant_evidence(setup):
    _,_,_ = setup
    result = search_documents('AGENCY001','AG001','What is the EPC rating?')
    assert result and 'EPC rating is B' in result[0]['excerpt']
    assert result[0]['filename']=='brochure.txt'

def test_agency_and_property_isolation(setup):
    assert not search_documents('AGENCY002','AG001','EPC rating')
    assert not search_documents('AGENCY001','AG002','EPC rating')

def test_no_match_and_empty_query(setup):
    assert search_documents('AGENCY001','AG001','swimming pool')==[]
    assert search_documents('AGENCY001','AG001','the and is')==[]

def test_api_requires_authorisation(setup):
    client,headers,_=setup
    response=client.post('/v1/properties/AG001/documents/ask',json={'question':'EPC rating?'})
    assert response.status_code==401

def test_api_with_source(setup):
    client,headers,_=setup
    response=client.post('/v1/properties/AG001/documents/ask',headers=headers,json={'question':'EPC rating?'})
    assert response.status_code==200
    assert response.json()['sources'][0]['filename']=='brochure.txt'

def test_api_does_not_leak_other_property(setup):
    client,headers,_=setup
    response=client.post('/v1/properties/AG002/documents/ask',headers=headers,json={'question':'EPC rating?'})
    assert response.status_code==404

def test_unsupported_document_format(setup):
    _,_,root=setup
    path=root/'bad.exe'; path.write_text('foo')
    with pytest.raises(ValueError,match='Only'):
        read_pages(path)

def test_reimport_replaces_old_content(setup):
    _,_,root=setup
    path=root/'brochure.txt'
    path.write_text('Property AG001 now has an EPC rating of A.',encoding='utf-8')
    import_document('AGENCY001','AG001',path)
    result=search_documents('AGENCY001','AG001','EPC rating')
    assert len(result)==1 and 'rating of A' in result[0]['excerpt']
