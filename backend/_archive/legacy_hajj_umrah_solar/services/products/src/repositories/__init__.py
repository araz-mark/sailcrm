"""Data access for the catalogue.

Every query here carries ``WHERE tenant_id = %s`` explicitly. The application
connects to Supabase as the ``postgres`` role, which holds BYPASSRLS, so the
row-level security policies on the catalogue tables do not constrain the app's
own connection — the tenant filter in this layer is the real isolation.
"""
