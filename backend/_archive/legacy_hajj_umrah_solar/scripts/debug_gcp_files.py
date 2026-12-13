
import os
import json
import base64
import ast
from typing import Optional, Dict, Any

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
elif os.path.exists('backend/.env'):
    load_dotenv('backend/.env')
else:
    load_dotenv()

BUCKET_NAME = os.getenv('MEDIA_GCP_BUCKET_NAME')
CREDENTIALS_JSON = os.getenv('MEDIA_GCP_CREDENTIALS_JSON')

def parse_credentials(creds_str):
    if not creds_str: return None
    creds_str = creds_str.strip()
    
    # 1. Base64
    if not creds_str.startswith('{'):
        try:
            decoded = base64.b64decode(creds_str).decode('utf-8')
            return json.loads(decoded)
        except: pass
    
    # 2. JSON
    try: return json.loads(creds_str)
    except: pass
    
    # 3. Literal
    try: return ast.literal_eval(creds_str)
    except: pass
    return None

def list_files():
    if not BUCKET_NAME or not CREDENTIALS_JSON:
        print("Missing env vars.")
        return

    print(f"Checking bucket: {BUCKET_NAME}")
    creds_info = parse_credentials(CREDENTIALS_JSON)
    if not creds_info:
        print("Invalid credentials.")
        return

    try:
        credentials = service_account.Credentials.from_service_account_info(creds_info)
        client = storage.Client(project=creds_info.get('project_id'), credentials=credentials)
        
        blobs = client.list_blobs(BUCKET_NAME, max_results=20)
        print("\n--- Files in Bucket (First 20) ---")
        for blob in blobs:
            print(f"Name: {blob.name}")
            print(f"Size: {blob.size} bytes")
            print(f"Content Type: {blob.content_type}")
            print("-" * 20)
            
    except Exception as e:
        print(f"Error listing files: {e}")
        print("NOTE: The service account might not have list permissions.")

if __name__ == "__main__":
    list_files()
