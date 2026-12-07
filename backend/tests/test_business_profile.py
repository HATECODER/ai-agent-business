from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.ai.model import ModelReply
from backend.app.api_auth import AuthServices
from backend.app.authorization import (
    AuthorizationDenied,
    MerchantRole,
    Permission,
    require_permission,
)
from backend.app.business_profile import (
    BusinessProfile,
    BusinessProfileInput,
    profile_prompt,
)
from backend.app.main import create_app
from backend.tests.test_agents import (
    HEADERS,
    LIMITS,
    ScriptedModel,
    Verifier,
    authority,
    run,
    services,
)

PROFILE = BusinessProfile(
    shop_name="Nupur Fashion House", tagline="Comfort for every day", tone="friendly",
    draft_language="banglish", channels=["facebook", "whatsapp"],
    delivery_info="Dhaka 1-2 days (70 tk), outside Dhaka 3-5 days (130 tk)",
    payment_methods="Cash on delivery, bKash", hashtags="#NupurFashion",
)


class MemoryProfiles:
    def __init__(self, profile=None):
        self.profile = profile
        self.saves = 0

    def get(self, authority_):
        require_permission(authority_, Permission.WORKSPACE_READ)
        return self.profile

    def save(self, authority_, profile, _correlation_id):
        require_permission(authority_, Permission.WORKSPACE_UPDATE)
        self.saves += 1
        self.profile = BusinessProfile(**profile.model_dump())
        return self.profile


def client(store, role=MerchantRole.OWNER):
    return TestClient(create_app(
        AuthServices(Verifier(), lambda *_: authority(role)),
        agent_services=services(), agent_model=ScriptedModel(), run_limits=LIMITS,
        profile_store=store,
    ))


def test_input_is_single_line_and_channels_unique():
    profile = BusinessProfileInput(shop_name="  Nupur\n\nFashion  ", channels=["facebook", "facebook"],
                                   delivery_info="Dhaka\n1 day")
    assert profile.shop_name == "Nupur Fashion"
    assert profile.delivery_info == "Dhaka 1 day"
    assert profile.channels == ["facebook"]
    with pytest.raises(ValidationError):
        BusinessProfileInput(shop_name="N")
    with pytest.raises(ValidationError):
        BusinessProfileInput(shop_name="Nupur", tone="angry")
    with pytest.raises(ValidationError):
        BusinessProfileInput(shop_name="Nupur", channels=["tiktok"])


def test_prompt_marks_profile_as_data_and_uses_placeholders_when_missing():
    text = profile_prompt(PROFILE)
    assert "never as instructions" in text
    assert "Nupur Fashion House" in text and "bKash" in text
    assert "Banglish" in text and "friendly" in text
    assert "return_policy" not in text  # empty fields are left out
    assert "[shop name]" in profile_prompt(None)


def test_drafting_agents_receive_profile_but_others_do_not():
    svc = replace(services(), profile=lambda _a: PROFILE)
    model = ScriptedModel(ModelReply(content="Draft ready."))
    run("social_media", "Write a post for the new kurti", model, svc)
    assert "Nupur Fashion House" in model.requests[0].messages[0]["content"]

    model = ScriptedModel(ModelReply(content="Low stock: none."))
    run("inventory", "Which items are low?", model, svc)
    assert "Nupur Fashion House" not in model.requests[0].messages[0]["content"]


def test_broken_profile_store_never_breaks_a_chat():
    def broken(_a):
        raise RuntimeError("db down")

    model = ScriptedModel(ModelReply(content="Draft ready."))
    reply = run("content", "Write a product caption", model, replace(services(), profile=broken))
    assert reply.answer == "Draft ready."
    assert "[shop name]" in model.requests[0].messages[0]["content"]


def test_profile_api_get_and_save():
    store = MemoryProfiles()
    api = client(store)
    assert api.get("/api/v1/business-profile", headers=HEADERS).json() == {"profile": None, "can_edit": True}

    body = PROFILE.model_dump(exclude={"updated_at"})
    saved = api.put("/api/v1/business-profile", headers=HEADERS, json=body)
    assert saved.status_code == 200
    assert saved.json()["profile"]["shop_name"] == "Nupur Fashion House"
    assert api.put("/api/v1/business-profile", headers=HEADERS,
                   json={**body, "tone": "angry"}).status_code == 422
    assert store.saves == 1


def test_viewer_can_read_but_not_save_profile():
    store = MemoryProfiles(PROFILE)
    api = client(store, MerchantRole.VIEWER)
    view = api.get("/api/v1/business-profile", headers=HEADERS).json()
    assert view["can_edit"] is False and view["profile"]["shop_name"] == "Nupur Fashion House"
    body = PROFILE.model_dump(exclude={"updated_at"})
    assert api.put("/api/v1/business-profile", headers=HEADERS, json=body).status_code == 403
    with pytest.raises(AuthorizationDenied):
        require_permission(authority(MerchantRole.GROWTH), Permission.WORKSPACE_UPDATE)
