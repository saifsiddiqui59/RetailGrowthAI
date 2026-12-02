"""Durable Azure Storage Queue client. Does NOT create or provision a queue."""
import re
from uuid import UUID

from azure.storage.queue import QueueClient

QUEUE_NAME = "retail-campaign-planning"
UUID_RE = re.compile(r"^[0-9a-f-]{36}$")


class AzurePlanningQueue:
    def __init__(self, connection_string: str):
        if not connection_string:
            raise ValueError("Azure Storage queue connection required")
        self.client = QueueClient.from_connection_string(
            connection_string, queue_name=QUEUE_NAME
        )  # no create_queue call

    def enqueue(self, campaign_id: str):
        if not isinstance(campaign_id, str) or not UUID_RE.fullmatch(campaign_id):
            raise ValueError("invalid campaign ID")
        if str(UUID(campaign_id)) != campaign_id:
            raise ValueError("noncanonical campaign ID")
        self.client.send_message(campaign_id)


class AzureRenderQueue(AzurePlanningQueue):
    def __init__(self, connection_string: str):
        if not connection_string:
            raise ValueError("Azure Storage queue connection required")
        self.client = QueueClient.from_connection_string(
            connection_string, queue_name="retail-reel-render"
        )  # does not provision a queue


class AzureFeature4CpuQueue(AzurePlanningQueue):
    """Separate v2 CPU queue: never dispatch these IDs to v1 render workers."""
    NAME = "retail-feature4-cpu-render"

    def __init__(self, connection_string: str):
        if not connection_string:
            raise ValueError("dedicated Feature4 CPU queue connection required")
        self.client = QueueClient.from_connection_string(
            connection_string, queue_name=self.NAME
        )  # no create_queue, no paid worker provisioning


class AzureFeature7EditQueue(AzurePlanningQueue):
    """F7 approved-edit renders, consumed only by the isolated F4 CPU worker."""
    NAME = "retail-feature7-edit-render"

    def __init__(self, connection_string: str):
        if not connection_string:
            raise ValueError("Feature7 edit queue connection required")
        self.client = QueueClient.from_connection_string(
            connection_string, queue_name=self.NAME
        )  # no create_queue, no paid worker provisioning

    def enqueue_edit(self, shop_id: str, job_id: str):
        for value in (shop_id, job_id):
            if (not isinstance(value, str) or not UUID_RE.fullmatch(value)
                    or str(UUID(value)) != value):
                raise ValueError("invalid Feature7 edit identity")
        self.client.send_message(shop_id + ":" + job_id)


class AzureFeature7ReviewQueue(AzurePlanningQueue):
    """F7 "Auto-edit this video" requests, consumed only by the F4 CPU worker."""
    NAME = "retail-feature7-review-produce"

    def __init__(self, connection_string: str):
        if not connection_string:
            raise ValueError("Feature7 review queue connection required")
        self.client = QueueClient.from_connection_string(
            connection_string, queue_name=self.NAME
        )  # no create_queue, no paid worker provisioning

    def enqueue_request(self, shop_id: str, request_id: str):
        for value in (shop_id, request_id):
            if (not isinstance(value, str) or not UUID_RE.fullmatch(value)
                    or str(UUID(value)) != value):
                raise ValueError("invalid Feature7 auto-edit identity")
        self.client.send_message(shop_id + ":" + request_id)
