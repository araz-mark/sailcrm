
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

def verify_cors():
    if not BUCKET_NAME or not CREDENTIALS_JSON:
        print("Missing env vars.")
        return

    creds_info = parse_credentials(CREDENTIALS_JSON)
    if not creds_info:
        print("Invalid credentials.")
        return

    try:
        credentials = service_account.Credentials.from_service_account_info(creds_info)
        client = storage.Client(project=creds_info.get('project_id'), credentials=credentials)
        bucket = client.bucket(BUCKET_NAME)
        
        bucket.reload() # Refresh metadata
        cors = bucket.cors
        
        print(f"Bucket: {BUCKET_NAME}")
        print("--- Active CORS Configuration ---")
        if cors:
            print(json.dumps(cors, indent=2))
        else:
            print("NO CORS CONFIGURATION FOUND!")
            
    except Exception as e:
        print(f"Error checking CORS: {e}")

if __name__ == "__main__":
    verify_cors()
