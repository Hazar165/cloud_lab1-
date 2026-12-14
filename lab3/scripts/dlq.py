from __future__ import annotations

import json
import os
import sys

from azure.servicebus import ServiceBusClient, ServiceBusMessage, ServiceBusSubQueue

QUEUE = os.environ.get("SERVICEBUS_QUEUE", "measurements")


def client() -> ServiceBusClient:
    return ServiceBusClient.from_connection_string(os.environ["SERVICEBUS_CONNECTION"])


def peek() -> None:
    with client() as sb, sb.get_queue_receiver(QUEUE, sub_queue=ServiceBusSubQueue.DEAD_LETTER) as rx:
        messages = rx.peek_messages(max_message_count=50)
        print(f"DLQ messages: {len(messages)}")
        for m in messages:
            body = json.loads(b"".join(m.body))
            print(json.dumps({
                "sequence_number": m.sequence_number,
                "delivery_count": m.delivery_count,
                "dead_letter_reason": m.dead_letter_reason,
                "dead_letter_error_description": (m.dead_letter_error_description or "")[:300],
                "enqueued_at": m.enqueued_time_utc.isoformat(),
                "body": body,
            }, ensure_ascii=False, indent=2))


def take(event_id: str, fix: bool) -> None:
    with client() as sb, sb.get_queue_receiver(QUEUE, sub_queue=ServiceBusSubQueue.DEAD_LETTER, max_wait_time=5) as rx:
        for m in rx.receive_messages(max_message_count=50, max_wait_time=5):
            body = json.loads(b"".join(m.body))
            if body.get("event_id") != event_id:
                rx.abandon_message(m)
                continue
            if fix:
                print("current body:", json.dumps(body["measurement"], ensure_ascii=False))
                unit = input("new unit (empty — keep): ").strip()
                if unit:
                    body["measurement"]["unit"] = unit
                with sb.get_queue_sender(QUEUE) as tx:
                    tx.send_messages(ServiceBusMessage(json.dumps(body, ensure_ascii=False)))
                print("resubmitted", event_id)
            else:
                print("purged", event_id)
            rx.complete_message(m)
            return
    print("not found:", event_id)


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("peek", "resubmit", "purge"):
        sys.exit("usage: python scripts/dlq.py peek | resubmit <event_id> | purge <event_id>")
    if sys.argv[1] == "peek":
        peek()
    else:
        take(sys.argv[2], fix=sys.argv[1] == "resubmit")
