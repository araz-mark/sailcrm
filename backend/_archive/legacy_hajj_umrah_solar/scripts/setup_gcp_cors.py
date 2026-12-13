
import os
import json
import ast
import base64
import sys
from typing import Optional, Dict, Any

# Try to import required packages
try:
    from google.cloud import storage
    from google.oauth2 import service_account
    from dotenv import load_dotenv
except ImportError as e:
    print(f"Missing required package: {e}")
    print("Please run: pip install google-cloud-storage python-dotenv")
    sys.exit(1)

# Load environment variables
# Try loading from .env.production first, then ./backend/.env, then .env
if os.path.exists('.env.production'):
    load_dotenv('.env.production')
    print("Loaded .env.production")
elif os.path.exists('backend/.env'):
    load_dotenv('backend/.env')
    print("Loaded backend/.env")
else:
    load_dotenv()
    print("Loaded .env (or system env vars)")

BUCKET_NAME = os.getenv('MEDIA_GCP_BUCKET_NAME')
CREDENTIALS_JSON = os.getenv('MEDIA_GCP_CREDENTIALS_JSON')

def parse_credentials(creds_str: str) -> Optional[Dict[str, Any]]:
    if not creds_str:
        return None
        
    creds_str = creds_str.strip()
    credentials_info = None

    # 1. Try Base64 Decode
    if not creds_str.startswith('{'):
        try:
            decoded = base64.b64decode(creds_str).decode('utf-8')
            credentials_info = json.loads(decoded)
            print("Decoded Base64 credentials.")
        except (Exception):
            pass

    # 2. Try Standard JSON
    if credentials_info is None:
        try:
            credentials_info = json.loads(creds_str)
            print("Parsed standard JSON credentials.")
        except json.JSONDecodeError:
            pass
    
    # 3. Try Literal Eval
    if credentials_info is None:
        try:
            credentials_info = ast.literal_eval(creds_str)
            print("Parsed single-quoted (literal) credentials.")
        except (ValueError, SyntaxError):
            pass

    return credentials_info

def configure_cors():
    if not BUCKET_NAME:
        print("Error: MEDIA_GCP_BUCKET_NAME not found in environment.")
        return
    if not CREDENTIALS_JSON:
        print("Error: MEDIA_GCP_CREDENTIALS_JSON not found in environment.")
        return

    creds_info = parse_credentials(CREDENTIALS_JSON)
    if not creds_info:
        print("Error: Failed to parse GCP credentials.")
        return

    try:
        credentials = service_account.Credentials.from_service_account_info(creds_info)
        client = storage.Client(project=creds_info.get('project_id'), credentials=credentials)
        bucket = client.bucket(BUCKET_NAME)

        print(f"Configuring CORS for bucket: {BUCKET_NAME}")

        # CORS Configuration
        cors_configuration = [
            {
                "origin": [
                    "https://app.aainfotec.com",
                    "https://www.app.aainfotec.com",
                    "https://crm.aainfotec.com",
                    "http://localhost:3000",
                    "http://localhost:8000"
                ],
                "method": ["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD"],
                "responseHeader": [
                    "Content-Type",
                    "Authorization",
                    "Content-Length",
                    "User-Agent",
                    "x-goog-resumable"
                ],
                "maxAgeSeconds": 3600
            }
        ]

        bucket.cors = cors_configuration
        bucket.patch()

        print("SUCCESS: CORS configuration updated.")
        print("Allowed Origins:")
        for origin in cors_configuration[0]['origin']:
            print(f" - {origin}")
            
    except Exception as e:
        print(f"Failed to configure CORS: {e}")

if __name__ == "__main__":
    configure_cors()
