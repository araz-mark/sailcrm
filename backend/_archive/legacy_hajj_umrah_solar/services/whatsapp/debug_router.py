import sys
import os

# Mock the environment 
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../')))
# Set some dummy env vars if needed
os.environ["APP_ENVIRONMENT"] = "development"

try:
    from backend.services.whatsapp.src.api.routers import router
    print("Router imported successfully")
    print("Registered routes:")
    for route in router.routes:
        print(f"- {route.path} [{route.name}] methods={route.methods}")
except Exception as e:
    print(f"Import failed: {e}")
    import traceback
    traceback.print_exc()
