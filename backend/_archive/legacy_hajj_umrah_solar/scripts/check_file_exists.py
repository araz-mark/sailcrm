
import os
import json
import base64
import ast
from typing import Optional

try:
    from google.cloud import storage
    from google.oauth2 import service_account
    from dotenv import load_dotenv
except ImportError:
    print("Please run: pip install google-cloud-storage python-dotenv")
    exit(1)

# Load env variables
if os.path.exists('.env.production'):
    load_dotenv('.env.production')
else:
    load_dotenv()

BUCKET_NAME = os.getenv('MEDIA_GCP_BUCKET_NAME')
CREDENTIALS_JSON = os.getenv('MEDIA_GCP_CREDENTIALS_JSON')

def parse_credentials(creds_str):
    if not creds_str: return None
    creds_str = creds_str.strip()
    try:
        if not creds_str.startswith('{'):
            return json.loads(base64.b64decode(creds_str).decode('utf-8'))
    except: pass
    try: return json.loads(creds_str)
    except: pass
    try: return ast.literal_eval(creds_str)
    except: pass
    return None

def check_file():
    blobs_to_check = [
        # Check without uploads/ prefix
        "documents/TestTenant/78f9ad45-0783-4394-a2e5-57d36c8ff47b.pdf",
        # Check with uploads/ prefix again just in case
        "uploads/documents/TestTenant/78f9ad45-0783-4394-a2e5-57d36c8ff47b.pdf"
    ]

    creds_info = parse_credentials(CREDENTIALS_JSON)
    if not creds_info: return

    try:
        credentials = service_account.Credentials.from_service_account_info(creds_info)
        client = storage.Client(project=creds_info.get('project_id'), credentials=credentials)
        bucket = client.bucket(BUCKET_NAME)
        
        print(f"Checking bucket: {BUCKET_NAME}")
        for path in blobs_to_check:
            blob = bucket.blob(path)
            if blob.exists():
                print(f"[FOUND] {path} (Size: {blob.size})")
            else:
                print(f"[MISSING] {path}")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    check_file()
