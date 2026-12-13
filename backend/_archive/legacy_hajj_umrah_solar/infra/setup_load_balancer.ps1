# ==========================================
# UNIFIED LOAD BALANCER SETUP SCRIPT
# Handles both Frontend (Bucket) and Backend (Cloud Run)
# ==========================================

# 1. SETUP VARIABLES
# ------------------
$PROJECT_ID = "hu-portal-481210"
$REGION     = "asia-south2"
$BUCKET_NAME = "app.aainfotec.com"    # The bucket you just created
$BACKEND_SERVICE_NAME = "api-gateway" # Name of your Cloud Run service (from backend-deploy.yml)

# 2. RESERVE STATIC IP
# --------------------
# We use ONE IP for both domains!
gcloud compute addresses create hu-portal-global-ip --ip-version=IPV4 --global

# 3. SETUP FRONTEND (STORAGE BUCKET)
# ----------------------------------
# Create a "Backend Bucket" for the frontend assets
gcloud compute backend-buckets create frontend-bucket-backend `
    --gcs-bucket-name=$BUCKET_NAME `
    --enable-cdn

# 4. SETUP BACKEND (CLOUD RUN NEG)
# --------------------------------
# Create Serverless NEG pointing to your Cloud Run Service
# NOTE: This fails if the Cloud Run service doesn't exist yet!
# So you MUST have deployed the backend at least once. 
# If you haven't, run the GitHub Action first or create a dummy service.
gcloud compute network-endpoint-groups create backend-api-neg `
    --region=$REGION `
    --network-endpoint-type=serverless `
    --cloud-run-service=$BACKEND_SERVICE_NAME

# Create Backend Service for the API
gcloud compute backend-services create backend-api-service `
    --global

# Add the NEG to the Backend Service
gcloud compute backend-services add-backend backend-api-service `
    --global `
    --network-endpoint-group=backend-api-neg `
    --network-endpoint-group-region=$REGION

# 5. CREATE URL MAP (ROUTING LOGIC)
# ---------------------------------
# This is the "Traffic Cop". It sends traffic based on the domain name.

# Create map with default rule (fallback to frontend)
gcloud compute url-maps create hu-portal-lb --default-backend-bucket=frontend-bucket-backend

# Add Path Matcher for CRM (Backend)
gcloud compute url-maps add-path-matcher hu-portal-lb `
    --path-matcher-name=crm-api-matcher `
    --default-service=backend-api-service `
    --new-hosts="crm.aainfotec.com"

# Add Path Matcher for APP (Frontend)
gcloud compute url-maps add-path-matcher hu-portal-lb `
    --path-matcher-name=frontend-matcher `
    --default-backend-bucket=frontend-bucket-backend `
    --new-hosts="app.aainfotec.com"

# 6. SETUP SSL CERTIFICATES
# -------------------------
# Google manages these automatically
gcloud compute ssl-certificates create hu-portal-cert `
    --domains="app.aainfotec.com,crm.aainfotec.com" `
    --global

# 7. ROUTE EVERYTHING (TARGET PROXY & FORWARDING RULE)
# ----------------------------------------------------
# Create HTTPS Proxy
gcloud compute target-https-proxies create hu-portal-https-proxy `
    --url-map=hu-portal-lb `
    --ssl-certificates=hu-portal-cert

# Connect the IP to the Proxy
gcloud compute forwarding-rules create hu-portal-https-rule `
    --load-balancing-scheme=EXTERNAL_MANAGED `
    --network-tier=PREMIUM `
    --address=hu-portal-global-ip `
    --target-https-proxy=hu-portal-https-proxy `
    --global `
    --ports=443

# 8. GET YOUR IP
# --------------
Write-Host "==================================================="
Write-Host "SETUP COMPLETE!"
Write-Host "Here is your Global IP Address:"
gcloud compute addresses describe hu-portal-global-ip --global --format="value(address)"
Write-Host "==================================================="
Write-Host "Please update your DNS A Records for 'app' and 'crm' to this IP."
