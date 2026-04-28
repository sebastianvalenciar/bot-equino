#!/usr/bin/env python3
import requests
import time
import argparse

def send_payload(payload, port: int = 10000):
    url = f"http://localhost:{port}/webhook"
    try:
        response = requests.post(url, json=payload)
        return response
    except requests.exceptions.ConnectionError:
        print(f"Error: No se pudo conectar a {url}.")
        return None

def build_text_payload(phone, body):
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "WABA_ID", "changes": [{"field": "messages", "value": {
            "messages": [{"from": phone, "type": "text", "text": {"body": body}, "id": "wamid.test"}]
        }}]}]
    }

def build_button_payload(phone, button_id):
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "WABA_ID", "changes": [{"field": "messages", "value": {
            "messages": [{"from": phone, "type": "interactive", "interactive": {
                "type": "button_reply", "button_reply": {"id": button_id}
            }, "id": "wamid.test"}]
        }}]}]
    }

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--type",
        choices=["text", "button_reply", "list_reply"],
        default="text",
    )
    parser.add_argument("--msg", type=str, default="hola")
    parser.add_argument("--button_id", type=str, default="btn_acepto")
    parser.add_argument(
        "--list_id",
        type=str,
        help="ID de la lista interactiva a enviar",
    )
    parser.add_argument("--wa_id", type=str, default=None)
    parser.add_argument("--n", type=int, default=1)
    args = parser.parse_args()

    run_prefix = int(time.time()) % 10000

    for i in range(args.n):
        # Si wa_id se pasa por argumento, se usa ese. Si no, se genera uno.
        phone = args.wa_id if args.wa_id else f"57300{run_prefix:04d}{i:03d}"

        if args.type == "text":
            payload = build_text_payload(phone, args.msg)
        elif args.type == "button_reply":
            payload = build_button_payload(phone, args.button_id)
        elif args.type == "list_reply":
            if not args.list_id:
                raise ValueError("Debes proveer --list_id para el tipo list_reply")
            msg_data = {
                "type": "interactive",
                "interactive": {
                    "type": "list_reply",
                    "list_reply": {"id": args.list_id, "title": "List Selection"},
                },
            }
            payload = {
                "object": "whatsapp_business_account",
                "entry": [{"id": "WABA_ID", "changes": [{"field": "messages", "value": {
                    "messages": [{**msg_data, "from": phone, "id": "wamid.test"}]
                }}]}]
            }

        res = send_payload(payload)
        if res:
            print(f"[{phone}] Type: {args.type} | Status: {res.status_code} | Res: {res.json()}")