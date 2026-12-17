import pytest

from aimonitor.core.event import LLMEvent, ToolEvent
from aimonitor.exporters.http import WebhookExporter


@pytest.mark.asyncio
async def test_webhook_exports_llm_and_tool_events():
    class FakeResponse:
        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self):
            self.payload = None

        async def post(self, url, *, json, timeout):
            self.payload = json
            return FakeResponse()

    exporter = WebhookExporter(url="https://example.com/events")
    client = FakeClient()
    exporter.client = client
    await exporter.export(
        [
            LLMEvent(
                provider="openai",
                model="gpt-4.1",
                operation="response",
                input_tokens=2,
                output_tokens=3,
            ),
            ToolEvent(llm_call_id="llm-call", tool_name="lookup"),
        ]
    )

    assert [event["event_type"] for event in client.payload] == [
        "llm_call",
        "tool_call",
    ]


@pytest.mark.asyncio
async def test_webhook_description_does_not_expose_credentials():
    exporter = WebhookExporter(
        url="https://user:url-password@example.com/hook?api_key=url-key",
        headers={
            "Authorization": "Bearer header-token",
            "X-Api-Key": "header-api-key",
        },
        auth=("basic-user", "basic-password"),
    )
    await exporter.connect()
    try:
        description = await exporter.describe()
    finally:
        await exporter.close()

    rendered_description = repr(description)
    for credential in (
        "url-password",
        "url-key",
        "header-token",
        "header-api-key",
        "basic-user",
        "basic-password",
    ):
        assert credential not in rendered_description
